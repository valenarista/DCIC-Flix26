import re

import httpx
import pytest

from app.chat.prompts import build_generation_messages, fallback_intent, normalize_intent
from app.chat.retriever import ChatRetriever
from app.chat.schemas import CandidateMovie, ChatIntent, RetrievalResult
from dcicflix_shared.contracts.assistant import ChatTurn
from dcicflix_shared.logging import correlation_id_var

pytestmark = pytest.mark.anyio

ID_MATRIX = "573a1390f29313caabcd0001"
ID_DARK_CITY = "573a1390f29313caabcd0002"
ID_TWELVE = "573a1390f29313caabcd0003"
ID_INCEPTION = "573a1390f29313caabcd0004"
ID_INTERSTELLAR = "573a1390f29313caabcd0005"
ID_INCEPTION_SHORT = "573a1390f29313caabcd0006"
ID_MEMENTO = "573a1390f29313caabcd0007"
ID_COMEDY_2015 = "573a1390f29313caabcd0008"

CATALOG = [
    {
        "_id": ID_MATRIX,
        "title": "The Matrix",
        "year": 1999,
        "genres": ["Action", "Sci-Fi"],
        "directors": ["Lana Wachowski", "Lilly Wachowski"],
        "writers": ["Lilly Wachowski"],
        "cast": ["Keanu Reeves", "Laurence Fishburne"],
        "plot": "A hacker learns the truth about simulated reality.",
        "fullplot": "Thomas Anderson discovers the world is a simulation.",
        "poster": "https://example.com/matrix.jpg",
        "runtime": 136,
        "imdb": {"rating": 8.7, "votes": 1_200_000},
        "awards": {"text": "Won 4 Oscars."},
    },
    {
        "_id": ID_DARK_CITY,
        "title": "Dark City",
        "year": 1998,
        "genres": ["Mystery", "Sci-Fi", "Thriller"],
        "directors": ["Alex Proyas"],
        "writers": ["Alex Proyas"],
        "cast": ["Rufus Sewell", "Jennifer Connelly"],
        "plot": "A man struggles with memories in a city with a twist ending.",
        "fullplot": "John Murdoch wakes up with amnesia and discovers a hidden twist.",
        "poster": None,
        "runtime": 100,
        "imdb": {"rating": 7.7, "votes": 150_000},
        "awards": {"text": "13 wins."},
    },
    {
        "_id": ID_TWELVE,
        "title": "Twelve Monkeys",
        "year": 1995,
        "genres": ["Mystery", "Sci-Fi", "Thriller"],
        "directors": ["Terry Gilliam"],
        "writers": ["Chris Marker"],
        "cast": ["Bruce Willis", "Brad Pitt"],
        "plot": "A convict travels back in time to stop a virus with a surprise twist.",
        "fullplot": "In a future devastated by disease, Cole goes back to the 1990s.",
        "poster": None,
        "runtime": 129,
        "imdb": {"rating": 8.1, "votes": 450_000},
        "awards": {"text": "Nominated for 2 Oscars."},
    },
    {
        "_id": ID_INCEPTION,
        "title": "Inception",
        "year": 2010,
        "genres": ["Action", "Adventure", "Sci-Fi"],
        "directors": ["Christopher Nolan"],
        "writers": ["Christopher Nolan"],
        "cast": ["Leonardo DiCaprio", "Joseph Gordon-Levitt"],
        "plot": "A thief enters shared dreams to plant an idea.",
        "fullplot": "Dom Cobb steals secrets through dream-sharing technology.",
        "poster": "https://example.com/inception.jpg",
        "runtime": 148,
        "imdb": {"rating": 8.8, "votes": 1_300_000},
        "awards": {"text": "Won 4 Oscars."},
    },
    {
        "_id": ID_INCEPTION_SHORT,
        "title": "Inception",
        "year": 2001,
        "genres": ["Short"],
        "directors": ["Unknown"],
        "writers": [],
        "cast": [],
        "plot": "An obscure student short.",
        "fullplot": None,
        "poster": None,
        "runtime": 8,
        "imdb": {"rating": 6.0, "votes": 12},
        "awards": {"text": None},
    },
    {
        "_id": ID_INTERSTELLAR,
        "title": "Interstellar",
        "year": 2014,
        "genres": ["Adventure", "Drama", "Sci-Fi"],
        "directors": ["Christopher Nolan"],
        "writers": ["Jonathan Nolan", "Christopher Nolan"],
        "cast": ["Matthew McConaughey", "Anne Hathaway"],
        "plot": "Explorers travel through a wormhole in space to save humanity.",
        "fullplot": "A team of astronauts searches for a habitable planet across galaxies.",
        "poster": "https://example.com/interstellar.jpg",
        "runtime": 169,
        "imdb": {"rating": 8.6, "votes": 900_000},
        "awards": {"text": "Won 1 Oscar."},
    },
    {
        "_id": ID_MEMENTO,
        "title": "Memento",
        "year": 2000,
        "genres": ["Mystery", "Thriller"],
        "directors": ["Christopher Nolan"],
        "writers": ["Christopher Nolan"],
        "cast": ["Guy Pearce"],
        "plot": "A man with short-term memory loss tracks his wife's killer.",
        "fullplot": None,
        "poster": None,
        "runtime": 113,
        "imdb": {"rating": 8.5, "votes": 800_000},
        "awards": {"text": None},
    },
    {
        "_id": ID_COMEDY_2015,
        "title": "Sunny Day",
        "year": 2015,
        "genres": ["Comedy"],
        "directors": ["Jane Doe"],
        "writers": [],
        "cast": ["Actor One"],
        "plot": "A light comedy with a surprise ending.",
        "fullplot": None,
        "poster": None,
        "runtime": 92,
        "imdb": {"rating": 7.0, "votes": 5_000},
        "awards": {"text": None},
    },
]


def _get_field(doc: dict, dotted: str) -> object:
    current: object = doc
    for part in dotted.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _match_condition(value: object, cond: object) -> bool:
    if isinstance(cond, dict):
        if "$in" in cond:
            targets = set(cond["$in"])
            if isinstance(value, list):
                return bool(set(value) & targets)
            return value in targets
        if "$all" in cond:
            return isinstance(value, list) and set(cond["$all"]).issubset(value)
        if "$regex" in cond:
            flags = re.IGNORECASE if "i" in cond.get("$options", "") else 0
            pattern = re.compile(cond["$regex"], flags)
            if isinstance(value, list):
                return any(isinstance(v, str) and pattern.search(v) for v in value)
            return isinstance(value, str) and bool(pattern.search(value))
        if "$gte" in cond and (value is None or value < cond["$gte"]):
            return False
        return not ("$lte" in cond and (value is None or value > cond["$lte"]))
    if isinstance(value, list):
        return cond in value
    return value == cond


def _matches(doc: dict, query: dict) -> bool:
    for key, cond in query.items():
        if key == "$or":
            if not any(_matches(doc, branch) for branch in cond):
                return False
        elif key == "$and":
            if not all(_matches(doc, branch) for branch in cond):
                return False
        elif not _match_condition(_get_field(doc, key), cond):
            return False
    return True


class FakeCursor:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    def sort(self, keys: list[tuple[str, int]]) -> "FakeCursor":
        for field, direction in reversed(keys):
            self._docs.sort(
                key=lambda doc: (_get_field(doc, field) is not None, _get_field(doc, field) or 0),
                reverse=direction < 0,
            )
        return self

    def limit(self, n: int) -> "FakeCursor":
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length: int) -> list[dict]:
        return self._docs[:length]


class FakeMoviesCollection:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs

    async def distinct(self, field: str) -> list[str]:
        return sorted({value for doc in self._docs for value in (doc.get(field) or [])})

    def find(self, query: dict, _projection: dict | None = None) -> FakeCursor:
        return FakeCursor([dict(doc) for doc in self._docs if _matches(doc, query)])


class FakeDb:
    def __init__(self, docs: list[dict] = CATALOG) -> None:
        self.movies = FakeMoviesCollection(docs)


def _rec_item(doc: dict, score: float, reason: str | None = None) -> dict:
    return {
        "movie_id": doc["_id"],
        "title": doc["title"],
        "year": doc["year"],
        "poster": doc["poster"],
        "genres": doc["genres"],
        "imdb_rating": doc["imdb"]["rating"],
        "score": score,
        "reason": reason,
    }


def test_normalize_and_fallback_intent_map_spanish_genres_and_decades():
    catalog_genres = {"Sci-Fi", "Thriller", "Drama", "Comedy", "Action"}
    raw = ChatIntent(
        intent="recommend",
        genres=["ciencia ficción", "suspenso", "Inventado"],
        year_from=1999,
        year_to=1990,
        search_query="  twist ending  ",
        mentioned_titles=["Inception", "inception"],
        people=["Christopher Nolan"],
        language="ES",
    )
    normalized = normalize_intent(raw, "Algo como Inception de Nolan", catalog_genres)
    assert normalized.genres == ["Sci-Fi", "Thriller"]
    assert normalized.year_from == 1990
    assert normalized.year_to == 1999
    assert normalized.mentioned_titles == ["Inception"]
    assert normalized.people == ["Christopher Nolan"]
    assert normalized.language == "es"

    fb = fallback_intent(
        "Recomendame una película de ciencia ficción de los 90 con un giro inesperado",
        catalog_genres,
    )
    assert fb.intent == "recommend"
    assert fb.genres == ["Sci-Fi"]
    assert fb.year_from == 1990
    assert fb.year_to == 1999
    assert fb.language == "es"


def test_fallback_intent_does_not_confuse_quantities_with_decades():
    catalog_genres = {"Comedy", "Drama", "Sci-Fi"}
    duration = fallback_intent("Recomendame una película de 90 minutos", catalog_genres)
    assert (duration.year_from, duration.year_to) == (None, None)

    count = fallback_intent("Dame 20 comedias buenas", catalog_genres)
    assert (count.year_from, count.year_to) == (None, None)

    explicit = fallback_intent("90s sci-fi", catalog_genres)
    assert (explicit.year_from, explicit.year_to) == (1990, 1999)

    apostrophe = fallback_intent("Best '70s dramas", catalog_genres)
    assert (apostrophe.year_from, apostrophe.year_to) == (1970, 1979)


def test_normalize_intent_drops_hallucinated_entities_and_completes_decade():
    catalog_genres = {"Sci-Fi", "Action"}
    message = "Recomendame una película de ciencia ficción de los 90 con un giro inesperado"
    raw = ChatIntent(
        intent="recommend",
        genres=["Sci-Fi"],
        year_from=1990,
        year_to=None,
        search_query="science fiction twist ending",
        mentioned_titles=[message, "The Matrix", "Akira"],
        people=["Keanu Reeves", "Jean-Claude Van Damme"],
        language="es",
    )
    normalized = normalize_intent(raw, message, catalog_genres)
    assert normalized.year_from == 1990
    assert normalized.year_to == 1999
    assert normalized.mentioned_titles == []
    assert normalized.people == []

    # Entidades presentes en el historial reciente sí se conservan.
    history = [ChatTurn(role="user", content="Me gustó mucho The Matrix")]
    follow_up = ChatIntent(
        intent="recommend",
        genres=["Sci-Fi"],
        year_from=None,
        year_to=None,
        search_query="simulated reality",
        mentioned_titles=["The Matrix", "Terminator 2"],
        people=["Keanu Reeves"],
        language="es",
    )
    grounded = normalize_intent(follow_up, "Algo parecido pero más oscuro", catalog_genres, history)
    assert grounded.mentioned_titles == ["The Matrix"]
    assert grounded.people == []


def test_build_generation_messages_uses_dedicated_prompt_when_empty_or_non_empty():
    intent = ChatIntent(
        intent="compare",
        genres=[],
        year_from=None,
        year_to=None,
        search_query="Inception Interstellar",
        mentioned_titles=["Inception", "Interstellar"],
        people=[],
        language="es",
    )
    empty = build_generation_messages(
        "¿Qué opinás de Dune: Part Two?",
        [],
        intent,
        RetrievalResult(candidates=[], missing_titles=["Dune: Part Two"]),
    )
    assert "No matching movies were found" in empty[0]["content"]
    assert "Dune: Part Two" in empty[0]["content"]

    candidate = CandidateMovie(
        id=ID_INCEPTION,
        title="Inception",
        year=2010,
        genres=["Sci-Fi"],
        directors=["Christopher Nolan"],
        writers=["Christopher Nolan"],
        cast=["Leonardo DiCaprio"],
        plot="Dream heist.",
        fullplot=None,
        poster=None,
        runtime=148,
        imdb_rating=8.8,
        imdb_votes=1_300_000,
        awards_text=None,
        pinned=True,
    )
    non_empty = build_generation_messages(
        "¿Qué tienen en común Inception e Interstellar?",
        [],
        intent,
        RetrievalResult(candidates=[candidate], missing_titles=[]),
    )
    assert "Compare the movies in CATALOG CONTEXT" in non_empty[0]["content"]
    assert "No matching movies were found" not in non_empty[0]["content"]
    assert "NOT IN CATALOG" not in non_empty[0]["content"]


async def test_retrieve_combines_search_filters_and_user_recs_with_request_id():
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.url.path == "/search":
            return httpx.Response(
                200,
                json={
                    "query": request.url.params["q"],
                    "model_version": "rec-1",
                    "items": [
                        _rec_item(CATALOG[1], 0.92),  # Dark City (1998, Sci-Fi)
                        _rec_item(CATALOG[7], 0.95),  # Sunny Day (2015, Comedy -> debe filtrarse)
                    ],
                },
            )
        if request.url.path == "/recommendations/users/usr_0042":
            return httpx.Response(
                200,
                json={
                    "user_id": "usr_0042",
                    "model_version": "rec-1",
                    "fallback": False,
                    "items": [
                        _rec_item(CATALOG[2], 0.88, "Porque valoraste alto Blade Runner"),
                    ],
                },
            )
        return httpx.Response(404)

    http = httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(handler))
    retriever = ChatRetriever(FakeDb(), http)
    intent = ChatIntent(
        intent="recommend",
        genres=["Sci-Fi"],
        year_from=1990,
        year_to=1999,
        search_query="plot twist surprise ending",
        mentioned_titles=[],
        people=[],
        language="es",
    )
    token = correlation_id_var.set("req-chat-1")
    try:
        result = await retriever.retrieve(intent, user_id="usr_0042")
    finally:
        correlation_id_var.reset(token)
        await http.aclose()

    ids = [movie.id for movie in result.candidates]
    assert ID_DARK_CITY in ids
    assert ID_TWELVE in ids
    assert ID_MATRIX in ids
    assert ID_COMEDY_2015 not in ids
    assert not result.degraded
    twelve = next(movie for movie in result.candidates if movie.id == ID_TWELVE)
    assert twelve.reason == "Porque valoraste alto Blade Runner"
    assert all(req.headers["X-Request-ID"] == "req-chat-1" for req in seen_requests)


async def test_retrieve_compare_pins_popular_exact_matches_and_tracks_missing():
    def handler(_: httpx.Request) -> httpx.Response:
        raise AssertionError("compare with resolved titles should not call recommender")

    http = httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(handler))
    retriever = ChatRetriever(FakeDb(), http)
    intent = ChatIntent(
        intent="compare",
        genres=[],
        year_from=None,
        year_to=None,
        search_query="Inception Interstellar",
        mentioned_titles=["Inception", "Interstellar", "Pelicula Inexistente"],
        people=[],
        language="es",
    )
    try:
        result = await retriever.retrieve(intent, user_id=None)
    finally:
        await http.aclose()

    assert [movie.id for movie in result.candidates] == [ID_INCEPTION, ID_INTERSTELLAR]
    assert all(movie.pinned for movie in result.candidates)
    assert result.missing_titles == ["Pelicula Inexistente"]


async def test_retrieve_similar_queries_recommender_and_excludes_seed():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/similar/{ID_INCEPTION}":
            return httpx.Response(
                200,
                json={
                    "movie_id": ID_INCEPTION,
                    "model_version": "rec-1",
                    "items": [_rec_item(CATALOG[6], 0.91, "Mismo director: Christopher Nolan")],
                },
            )
        return httpx.Response(200, json={"query": "x", "model_version": "rec-1", "items": []})

    http = httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(handler))
    retriever = ChatRetriever(FakeDb(), http)
    intent = ChatIntent(
        intent="similar",
        genres=[],
        year_from=None,
        year_to=None,
        search_query="Inception",
        mentioned_titles=["Inception"],
        people=[],
        language="es",
    )
    try:
        result = await retriever.retrieve(intent, user_id=None)
    finally:
        await http.aclose()

    assert [movie.id for movie in result.candidates] == [ID_MEMENTO]
    assert result.candidates[0].reason == "Mismo director: Christopher Nolan"


async def test_retrieve_degrades_cleanly_when_recommender_is_down():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    http = httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(down))
    retriever = ChatRetriever(FakeDb(), http)
    intent = ChatIntent(
        intent="recommend",
        genres=["Sci-Fi"],
        year_from=1990,
        year_to=1999,
        search_query="twist",
        mentioned_titles=[],
        people=[],
        language="es",
    )
    try:
        result = await retriever.retrieve(intent, user_id="usr_0042")
    finally:
        await http.aclose()

    assert result.degraded
    assert {movie.id for movie in result.candidates} == {ID_MATRIX, ID_DARK_CITY, ID_TWELVE}


async def test_retrieve_returns_empty_when_strict_filters_have_no_matches():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "query": "western",
                "model_version": "rec-1",
                "items": [_rec_item(CATALOG[0], 0.9)],
            },
        )

    http = httpx.AsyncClient(base_url="http://recommender", transport=httpx.MockTransport(handler))
    retriever = ChatRetriever(FakeDb(), http)
    intent = ChatIntent(
        intent="recommend",
        genres=["Western"],
        year_from=1900,
        year_to=1910,
        search_query="western",
        mentioned_titles=[],
        people=[],
        language="es",
    )
    try:
        result = await retriever.retrieve(intent, user_id=None)
    finally:
        await http.aclose()

    assert result.candidates == []
