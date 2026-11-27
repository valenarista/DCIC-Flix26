import json

import pytest
from pydantic import ValidationError

from dcicflix_shared.contracts.assistant import (
    MAX_CHAT_HISTORY,
    MAX_CHAT_MESSAGE_LENGTH,
    MAX_CHAT_TURN_LENGTH,
    ChatDoneEvent,
    ChatErrorEvent,
    ChatMovie,
    ChatRequest,
    ChatStatusEvent,
    ChatTokenEvent,
    ChatTurn,
    format_sse,
)

MOVIE_ID = "573a1390f29313caabcd4135"


def test_chat_request_strips_message_and_accepts_history_and_user():
    request = ChatRequest(
        message="  Recomendame ciencia ficción de los 90  ",
        history=[
            ChatTurn(role="user", content="  Hola  "),
            ChatTurn(role="assistant", content="¿Qué género buscás?"),
        ],
        user_id="usr_0042",
    )
    assert request.message == "Recomendame ciencia ficción de los 90"
    assert request.history[0].content == "Hola"
    assert request.user_id == "usr_0042"


@pytest.mark.parametrize(
    "payload",
    [
        {"message": ""},
        {"message": "   \n\t  "},
        {"message": "x" * (MAX_CHAT_MESSAGE_LENGTH + 1)},
        {"message": "hola", "user_id": "invalid"},
        {
            "message": "hola",
            "history": [{"role": "user", "content": "hi"}] * (MAX_CHAT_HISTORY + 1),
        },
        {"message": "hola", "history": [{"role": "user", "content": "   "}]},
        {
            "message": "hola",
            "history": [{"role": "assistant", "content": "x" * (MAX_CHAT_TURN_LENGTH + 1)}],
        },
        {"message": "hola", "history": [{"role": "system", "content": "hi"}]},
    ],
    ids=[
        "empty-message",
        "blank-message",
        "message-too-long",
        "invalid-user-id",
        "history-too-long",
        "blank-turn",
        "turn-too-long",
        "invalid-role",
    ],
)
def test_chat_request_rejects_invalid_payloads(payload):
    with pytest.raises(ValidationError):
        ChatRequest.model_validate(payload)


def test_chat_sse_events_serialize_with_expected_shape():
    movie = ChatMovie(
        id=MOVIE_ID,
        title="The Matrix",
        year=1999,
        genres=["Action", "Sci-Fi"],
        poster="https://example.com/matrix.jpg",
        imdb_rating=8.7,
    )
    status_frame = format_sse("status", ChatStatusEvent(stage="searching"))
    token_frame = format_sse("token", ChatTokenEvent(text="Te recomiendo "))
    done_frame = format_sse("done", ChatDoneEvent(movie_ids=[MOVIE_ID], movies=[movie]))
    error_frame = format_sse("error", ChatErrorEvent(code="LLM_UNAVAILABLE", message="No responde"))

    assert status_frame == 'event: status\ndata: {"stage":"searching"}\n\n'
    assert token_frame == 'event: token\ndata: {"text":"Te recomiendo "}\n\n'
    assert error_frame.startswith("event: error\ndata: ")
    assert done_frame.startswith("event: done\ndata: ")
    assert done_frame.endswith("\n\n")
    done_data = json.loads(done_frame.split("data: ", 1)[1])
    assert done_data == {
        "movie_ids": [MOVIE_ID],
        "movies": [
            {
                "id": MOVIE_ID,
                "title": "The Matrix",
                "year": 1999,
                "genres": ["Action", "Sci-Fi"],
                "poster": "https://example.com/matrix.jpg",
                "imdb_rating": 8.7,
            }
        ],
    }


def test_chat_movie_rejects_invalid_object_id():
    with pytest.raises(ValidationError):
        ChatMovie(id="not-a-hex-id", title="Heat")
