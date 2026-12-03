"""Prompts, normalización de intención y armado de contexto del chat RAG (PLAN.md §8).

Presupuesto de contexto pensado para `llama3.2:3b` (4.096 tokens, ADR 0001): ~8 candidatos
compactos, historial acotado a los últimos 6 turnos truncados y generación <= 700 tokens."""

import re
import unicodedata
from collections.abc import Collection, Sequence

from app.chat.schemas import CandidateMovie, ChatIntent, IntentKind, RetrievalResult
from dcicflix_shared.contracts.assistant import ChatTurn
from dcicflix_shared.contracts.documents import YEAR_MAX, YEAR_MIN
from dcicflix_shared.llm import LlmMessage

INTENT_TASK = "chat_intent"
INTENT_PROMPT_VERSION = 2
GENERATION_MAX_TOKENS = 700
GENERATION_TEMPERATURE = 0.3

MAX_INTENT_HISTORY_TURNS = 4
MAX_INTENT_TURN_CHARS = 240
MAX_GEN_TURN_CHARS = 400
MAX_PLOT_CHARS = 320
MAX_COMPARE_PLOT_CHARS = 600
MAX_MENTIONED_TITLES = 4
MAX_PEOPLE = 4

CANONICAL_GENRES: tuple[str, ...] = (
    "Action",
    "Adventure",
    "Animation",
    "Biography",
    "Comedy",
    "Crime",
    "Documentary",
    "Drama",
    "Family",
    "Fantasy",
    "Film-Noir",
    "History",
    "Horror",
    "Music",
    "Musical",
    "Mystery",
    "News",
    "Romance",
    "Sci-Fi",
    "Short",
    "Sport",
    "Thriller",
    "War",
    "Western",
)

# Vocabulario ES/EN hacia los nombres exactos de `dcicflix.movies.genres`.
GENRE_ALIASES: dict[str, str] = {
    "action": "Action",
    "accion": "Action",
    "adventure": "Adventure",
    "aventura": "Adventure",
    "aventuras": "Adventure",
    "animation": "Animation",
    "animacion": "Animation",
    "animada": "Animation",
    "animadas": "Animation",
    "biography": "Biography",
    "biografia": "Biography",
    "biografica": "Biography",
    "biopic": "Biography",
    "comedy": "Comedy",
    "comedia": "Comedy",
    "comedias": "Comedy",
    "crime": "Crime",
    "crimen": "Crime",
    "policial": "Crime",
    "documentary": "Documentary",
    "documental": "Documentary",
    "documentales": "Documentary",
    "drama": "Drama",
    "dramatica": "Drama",
    "family": "Family",
    "familia": "Family",
    "familiar": "Family",
    "fantasy": "Fantasy",
    "fantasia": "Fantasy",
    "fantastica": "Fantasy",
    "film-noir": "Film-Noir",
    "film noir": "Film-Noir",
    "cine negro": "Film-Noir",
    "noir": "Film-Noir",
    "history": "History",
    "historia": "History",
    "historica": "History",
    "horror": "Horror",
    "terror": "Horror",
    "miedo": "Horror",
    "music": "Music",
    "musica": "Music",
    "musical": "Musical",
    "musicales": "Musical",
    "mystery": "Mystery",
    "misterio": "Mystery",
    "intriga": "Mystery",
    "news": "News",
    "romance": "Romance",
    "romantica": "Romance",
    "romanticas": "Romance",
    "sci-fi": "Sci-Fi",
    "sci fi": "Sci-Fi",
    "scifi": "Sci-Fi",
    "science fiction": "Sci-Fi",
    "ciencia ficcion": "Sci-Fi",
    "short": "Short",
    "corto": "Short",
    "cortometraje": "Short",
    "sport": "Sport",
    "sports": "Sport",
    "deporte": "Sport",
    "deportes": "Sport",
    "thriller": "Thriller",
    "suspenso": "Thriller",
    "suspense": "Thriller",
    "war": "War",
    "guerra": "War",
    "belica": "War",
    "western": "Western",
    "oeste": "Western",
    "vaqueros": "Western",
}

LANGUAGE_NAMES: dict[str, str] = {
    "es": "Spanish",
    "en": "English",
    "pt": "Portuguese",
    "fr": "French",
    "it": "Italian",
    "de": "German",
}

_COMPARE_RE = re.compile(
    r"\b(en comun|compar\w*|diferencia\w*|similitud\w*|versus|vs\.?|in common|compare)\b"
)
_SIMILAR_RE = re.compile(r"\b(parecid\w*|similar\w*|como|estilo|like)\b")
# Exige marcador explícito ("de los 90", "los 80", "años 90", "'90s", "90s") para no
# confundir cantidades como "90 minutos" o "20 comedias" con décadas.
_SHORT_DECADE_RE = re.compile(
    r"(?:\b(?:de\s+los|los|anos|decada\s+del?)\s+|')([2-9]0)s?\b|\b([2-9]0)s\b"
)
_FULL_DECADE_RE = re.compile(r"\b(19[2-9]0|20[0-2]0)s\b")
_YEAR_RE = re.compile(r"\b(19\d{2}|20[0-2]\d)\b")
_WORD_RE = re.compile(r"[a-z0-9]+")
_SPANISH_HINT_RE = re.compile(
    r"\b(pelicula\w*|recomend\w*|quiero|busco|que|como|tienen|comun|alguna|algo|para|ver|hoy)\b"
)
_ENTITY_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "del",
        "los",
        "las",
        "una",
        "con",
        "por",
        "para",
        "que",
        "como",
    }
)

INTENT_SYSTEM_PROMPT = """You extract structured movie-search intent for the DCIC-Flix26 catalog.
Return ONLY valid JSON matching the requested schema.

Rules:
- intent:
  - "recommend": user asks for movie recommendations or discovery.
  - "similar": user asks for movies similar to specific title(s).
  - "compare": user compares two or more movies or asks what they have in common.
  - "info": user asks factual questions about specific movie(s).
  - "other": greeting, thanks, or question about what you can do (no movie search needed).
- genres: use ONLY canonical English genres from this list:
  Action, Adventure, Animation, Biography, Comedy, Crime, Documentary, Drama, Family, Fantasy,
  Film-Noir, History, Horror, Music, Musical, Mystery, News, Romance, Sci-Fi, Short, Sport,
  Thriller, War, Western.
- year_from / year_to: integer years or null. Example: "de los 90" -> 1990 and 1999.
- search_query: concise English keywords describing themes, mood, plot elements, directors or
  actors (because catalog plots are indexed in English). Empty string if intent is "other".
- mentioned_titles: ONLY exact movie titles explicitly named in the message or recent conversation.
  Leave [] if none were named; never suggest movies here.
- people: ONLY directors or actors explicitly named by the user. Leave [] if none were named.
- language: ISO 639-1 code of the user's message ("es", "en", "pt", "fr", "it", "de").

Examples:
User: "Recomendame una película de ciencia ficción de los 90 con un giro inesperado"
JSON: {"intent":"recommend","genres":["Sci-Fi"],"year_from":1990,"year_to":1999,\
"search_query":"science fiction unexpected plot twist surprise ending",\
"mentioned_titles":[],"people":[],"language":"es"}

User: "¿Qué tienen en común Inception e Interstellar?"
JSON: {"intent":"compare","genres":[],"year_from":null,"year_to":null,\
"search_query":"Inception Interstellar","mentioned_titles":["Inception","Interstellar"],\
"people":[],"language":"es"}"""

TASK_INSTRUCTIONS: dict[IntentKind, str] = {
    "compare": (
        "Compare the movies in CATALOG CONTEXT directly: highlight what they have in common "
        "(director, genres, themes, writers, cast, style) and their main differences."
    ),
    "info": "Answer the user's question directly using the movie details in CATALOG CONTEXT.",
    "similar": (
        "Recommend 2 to 4 of the best matching movies from CATALOG CONTEXT and explain briefly "
        "why each is similar to what the user asked for, using exact titles and years."
    ),
    "recommend": (
        "Recommend 2 to 4 of the best matching movies from CATALOG CONTEXT and explain briefly "
        "why each fits the user's request, using exact titles and years."
    ),
    "other": "Reply concisely to the user.",
}

GENERATION_SYSTEM_PROMPT = """You are the DCIC-Flix26 movie assistant.
Reply naturally and concisely in {language} using ONLY the movies in CATALOG CONTEXT below.

Rules:
1. {task_instruction}
2. NEVER invent movies or mention titles that are not listed in CATALOG CONTEXT.
3. Keep every movie title in its exact original spelling from CATALOG CONTEXT (never translate
   movie titles).
4. State only facts supported by CATALOG CONTEXT (title, year, genres, directors, writers, cast,
   runtime, IMDb rating, awards, plot).{missing_clause}
5. On the very last line of your answer, write `CITED: ` followed by the comma-separated bracket
   numbers of the movies you discussed or recommended (e.g. `CITED: 1, 3`), or `CITED: none` if
   none. Write nothing after that line.

CATALOG CONTEXT:
{context}"""

EMPTY_CATALOG_SYSTEM_PROMPT = """You are the DCIC-Flix26 movie assistant.
Reply concisely in {language}.
No matching movies were found in the DCIC-Flix26 catalog for this request.
Tell the user clearly that no matching movie was found in the DCIC-Flix26 catalog and suggest
adjusting the filters. Do NOT invent or recommend any movie titles.{missing_clause}
End on a new final line with: CITED: none"""

OTHER_SYSTEM_PROMPT = """You are the DCIC-Flix26 movie assistant.
Reply briefly in {language}. Explain that you can recommend movies from the DCIC-Flix26 catalog
by genre, decade, mood, director, or similarity to titles they like, and compare films in the
catalog. Do not invent or recommend specific movies here.
End on a new final line with: CITED: none"""


def fold_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_like = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(ascii_like.lower().split())


def truncate(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: limit - 1].rsplit(" ", 1)[0]
    return f"{cut or cleaned[: limit - 1]}…"


def map_genre(raw: str, catalog_genres: Collection[str]) -> str | None:
    folded = fold_text(raw)
    if not folded:
        return None
    canonical = GENRE_ALIASES.get(folded)
    if canonical is not None:
        return canonical if (not catalog_genres or canonical in catalog_genres) else None
    by_fold = {fold_text(genre): genre for genre in catalog_genres}
    return by_fold.get(folded)


def _dedupe_clean(values: Sequence[str], limit: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        cleaned = " ".join(raw.split())
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            result.append(cleaned)
            if len(result) == limit:
                break
    return result


def normalize_language(raw: str, message: str) -> str:
    code = raw.strip().lower()[:2]
    if code in LANGUAGE_NAMES:
        return code
    return "es" if _SPANISH_HINT_RE.search(fold_text(message)) else "en"


def _is_grounded(value: str, source_text: str, source_words: set[str]) -> bool:
    folded = fold_text(value)
    if not folded:
        return False
    if re.search(rf"(?<!\w){re.escape(folded)}(?!\w)", source_text):
        return True
    tokens = [w for w in _WORD_RE.findall(folded) if len(w) >= 3 and w not in _ENTITY_STOPWORDS]
    return any(tok in source_words for tok in tokens)


def _extract_decade_start(folded_message: str) -> int | None:
    if full_decade := _FULL_DECADE_RE.search(folded_message):
        return int(full_decade.group(1))
    if short_decade := _SHORT_DECADE_RE.search(folded_message):
        return 1900 + int(short_decade.group(1) or short_decade.group(2))
    return None


def normalize_intent(
    raw: ChatIntent,
    message: str,
    catalog_genres: Collection[str],
    history: Sequence[ChatTurn] = (),
) -> ChatIntent:
    genres: list[str] = []
    for item in raw.genres:
        mapped = map_genre(item, catalog_genres)
        if mapped and mapped not in genres:
            genres.append(mapped)

    folded_message = fold_text(message)
    year_from = raw.year_from if raw.year_from and YEAR_MIN <= raw.year_from <= YEAR_MAX else None
    year_to = raw.year_to if raw.year_to and YEAR_MIN <= raw.year_to <= YEAR_MAX else None
    if (
        year_from is not None
        and year_to is None
        and _extract_decade_start(folded_message) == year_from
    ):
        year_to = min(year_from + 9, YEAR_MAX)
    if year_from is not None and year_to is not None and year_from > year_to:
        year_from, year_to = year_to, year_from

    recent_history = history[-MAX_INTENT_HISTORY_TURNS:]
    source_text = fold_text(" ".join([message, *(turn.content for turn in recent_history)]))
    source_words = set(_WORD_RE.findall(source_text))

    # Modelos chicos a veces inventan actores o títulos no nombrados por el usuario; descartarlos
    # evita filtros espurios en MongoDB. En compare/info/similar permitimos títulos traducidos.
    raw_titles = [
        title
        for title in _dedupe_clean(raw.mentioned_titles, MAX_MENTIONED_TITLES * 2)
        if not (fold_text(title) == folded_message and len(folded_message.split()) >= 5)
    ]
    if raw.intent == "recommend":
        raw_titles = [
            title for title in raw_titles if _is_grounded(title, source_text, source_words)
        ]
    mentioned_titles = raw_titles[:MAX_MENTIONED_TITLES]

    people = [
        person
        for person in _dedupe_clean(raw.people, MAX_PEOPLE * 2)
        if _is_grounded(person, source_text, source_words)
    ][:MAX_PEOPLE]

    return ChatIntent(
        intent=raw.intent,
        genres=genres,
        year_from=year_from,
        year_to=year_to,
        search_query=" ".join(raw.search_query.split())[:200],
        mentioned_titles=mentioned_titles,
        people=people,
        language=normalize_language(raw.language, message),
    )


def fallback_intent(message: str, catalog_genres: Collection[str]) -> ChatIntent:
    """Respaldo determinista si el modelo de 3B no logra devolver JSON válido en etapa 1."""
    folded = fold_text(message)
    genres: list[str] = []
    for alias, canonical in GENRE_ALIASES.items():
        if (
            canonical not in genres
            and (not catalog_genres or canonical in catalog_genres)
            and re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", folded)
        ):
            genres.append(canonical)

    year_from: int | None = None
    year_to: int | None = None
    if (decade_start := _extract_decade_start(folded)) is not None:
        year_from, year_to = decade_start, decade_start + 9
    else:
        years = [int(y) for y in _YEAR_RE.findall(folded) if YEAR_MIN <= int(y) <= YEAR_MAX]
        if len(years) == 1:
            year_from = year_to = years[0]
        elif len(years) >= 2:
            year_from, year_to = min(years), max(years)

    intent: IntentKind = "recommend"
    if _COMPARE_RE.search(folded):
        intent = "compare"
    elif _SIMILAR_RE.search(folded):
        intent = "similar"

    language = "es" if _SPANISH_HINT_RE.search(folded) else "en"
    return ChatIntent(
        intent=intent,
        genres=genres,
        year_from=year_from,
        year_to=year_to,
        search_query=" ".join(message.split())[:200],
        mentioned_titles=[],
        people=[],
        language=language,
    )


def build_intent_user_prompt(message: str, history: Sequence[ChatTurn]) -> str:
    if not history:
        return f"Message: {message}"
    recent = history[-MAX_INTENT_HISTORY_TURNS:]
    lines = [f"{turn.role}: {truncate(turn.content, MAX_INTENT_TURN_CHARS)}" for turn in recent]
    return "Recent conversation:\n" + "\n".join(lines) + f"\n\nCurrent message: {message}"


def _format_candidate(index: int, movie: CandidateMovie, *, rich: bool) -> str:
    year = str(movie.year) if movie.year is not None else "unknown year"
    header = f"[{index}] {movie.title} ({year})"
    if movie.related:
        header += " [Related]"
    parts = [header]
    if movie.genres:
        parts.append(f"Genres: {', '.join(movie.genres)}")
    if movie.directors:
        directors = movie.directors if rich else movie.directors[:2]
        parts.append(f"Directors: {', '.join(directors)}")
    if rich and movie.writers:
        parts.append(f"Writers: {', '.join(movie.writers[:3])}")
    if movie.cast:
        parts.append(f"Cast: {', '.join(movie.cast[: 5 if rich else 4])}")
    if rich and movie.runtime:
        parts.append(f"Runtime: {movie.runtime} min")
    if movie.imdb_rating is not None:
        parts.append(f"IMDb: {movie.imdb_rating:.1f}")
    if rich and movie.awards_text:
        parts.append(f"Awards: {truncate(movie.awards_text, 120)}")
    if movie.reason:
        parts.append(f"User profile note: {movie.reason}")
    raw_plot = (movie.fullplot or movie.plot) if rich else (movie.plot or movie.fullplot)
    if raw_plot:
        limit = MAX_COMPARE_PLOT_CHARS if rich else MAX_PLOT_CHARS
        parts.append(f"Plot: {truncate(raw_plot, limit)}")
    return " | ".join(parts)


def format_catalog_context(intent: ChatIntent, retrieval: RetrievalResult) -> str:
    rich_mode = intent.intent in ("compare", "info")
    lines: list[str] = []
    for index, movie in enumerate(retrieval.candidates, start=1):
        lines.append(_format_candidate(index, movie, rich=rich_mode and movie.pinned))
    if not lines:
        lines.append("(no matching movies found in the DCIC-Flix26 catalog)")
    if retrieval.missing_titles:
        lines.append("NOT IN CATALOG: " + ", ".join(retrieval.missing_titles))
    return "\n".join(lines)


def build_generation_messages(
    message: str,
    history: Sequence[ChatTurn],
    intent: ChatIntent,
    retrieval: RetrievalResult,
) -> list[LlmMessage]:
    language_name = LANGUAGE_NAMES.get(intent.language, "Spanish")
    if intent.intent == "other":
        system = OTHER_SYSTEM_PROMPT.format(language=language_name)
    elif not retrieval.candidates:
        missing_clause = (
            "\nSpecifically mention that these titles are not in the catalog: "
            + ", ".join(retrieval.missing_titles)
            + "."
            if retrieval.missing_titles
            else ""
        )
        system = EMPTY_CATALOG_SYSTEM_PROMPT.format(
            language=language_name, missing_clause=missing_clause
        )
    else:
        context = format_catalog_context(intent, retrieval)
        missing_clause = (
            "\n   Also state clearly that any title listed under NOT IN CATALOG is not in the "
            "DCIC-Flix26 catalog and do not invent details about it."
            if retrieval.missing_titles
            else ""
        )
        system = GENERATION_SYSTEM_PROMPT.format(
            language=language_name,
            task_instruction=TASK_INSTRUCTIONS[intent.intent],
            missing_clause=missing_clause,
            context=context,
        )

    messages: list[LlmMessage] = [{"role": "system", "content": system}]
    for turn in history:
        messages.append({"role": turn.role, "content": truncate(turn.content, MAX_GEN_TURN_CHARS)})
    messages.append({"role": "user", "content": message})
    return messages
