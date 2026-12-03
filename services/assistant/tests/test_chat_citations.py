from app.chat.citations import CitationStreamFilter, extract_cited_movies
from app.chat.schemas import CandidateMovie


def _movie(movie_id: str, title: str, year: int = 1999) -> CandidateMovie:
    return CandidateMovie(
        id=movie_id,
        title=title,
        year=year,
        genres=["Sci-Fi"],
        directors=[],
        writers=[],
        cast=[],
        plot=None,
        fullplot=None,
        poster=None,
        runtime=None,
        imdb_rating=8.0,
        imdb_votes=100_000,
        awards_text=None,
    )


M1 = _movie("573a1390f29313caabcd0001", "The Matrix", 1999)
M2 = _movie("573a1390f29313caabcd0002", "The Matrix Reloaded", 2003)
M3 = _movie("573a1390f29313caabcd0003", "Dark City", 1998)
M4 = _movie("573a1390f29313caabcd0004", "Her", 2013)


def test_stream_filter_hides_cited_line_even_split_character_by_character():
    raw = "Te recomiendo The Matrix y Dark City.\n\nCITED: 1, 3\n"
    filt = CitationStreamFilter()
    emitted = "".join(filt.feed(ch) for ch in raw) + filt.finish()

    assert emitted == "Te recomiendo The Matrix y Dark City."
    assert filt.full_text == raw


def test_stream_filter_flushes_everything_when_cited_line_is_absent():
    raw = "No encontré películas que encajen."
    filt = CitationStreamFilter()
    emitted = "".join(filt.feed(part) for part in ["No encontré ", "películas que encajen."])
    emitted += filt.finish()

    assert emitted == raw


def test_stream_filter_does_not_truncate_words_containing_cited():
    raw = "I am excited: this film, as cited: a true gem.\n\ncited: 1\n"
    filt = CitationStreamFilter()
    emitted = "".join(filt.feed(ch) for ch in raw) + filt.finish()

    assert emitted == "I am excited: this film, as cited: a true gem."
    assert extract_cited_movies(filt.full_text, [M1, M3]) == [M1]


def test_extract_cited_movies_reads_valid_indices_and_ignores_hallucinations():
    text = "Mirá Dark City y The Matrix.\nCITED: 3, 1, 99, 3"
    cited = extract_cited_movies(text, [M1, M2, M3])

    assert [movie.id for movie in cited] == [M3.id, M1.id]


def test_extract_cited_movies_respects_explicit_none():
    text = "No encontré ninguna coincidencia exacta, aunque Dark City se acerca.\nCITED: none"
    assert extract_cited_movies(text, [M1, M3]) == []


def test_extract_cited_movies_falls_back_to_titles_longest_first():
    text = "Si te gustó The Matrix Reloaded, también probá The Matrix y Dark City."
    cited = extract_cited_movies(text, [M1, M2, M3])

    assert [movie.id for movie in cited] == [M2.id, M1.id, M3.id]


def test_short_title_fallback_requires_exact_case():
    assert extract_cited_movies("I told her to watch Dark City.", [M3, M4]) == [M3]
    assert extract_cited_movies("Te recomiendo Her por su guion.", [M3, M4]) == [M4]
