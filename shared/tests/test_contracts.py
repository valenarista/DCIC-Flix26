import pytest
from pydantic import ValidationError

from dcicflix_shared.contracts.messages import Envelope, InteractionSubmit

# Ejemplo de PLAN.md §5.2
SUBMIT_JSON = """{
  "message_id": "6f1c2a9e-0d1b-4c1f-9a77-3b2b5d8e9f10",
  "type": "interaction.submit",
  "schema_version": 1,
  "occurred_at": "2026-11-24T18:31:02Z",
  "producer": "gateway",
  "correlation_id": "req-8b1d",
  "payload": {
    "interaction_id": "6f1c2a9e-0d1b-4c1f-9a77-3b2b5d8e9f10",
    "user_id": "usr_0042",
    "movie_id": "573a1390f29313caabcd4135",
    "rating": 4,
    "text": "Gran película, el final me sorprendió."
  }
}"""


def test_plan_example_parses_as_interaction_submit():
    envelope = Envelope[InteractionSubmit].model_validate_json(SUBMIT_JSON)
    assert envelope.type == InteractionSubmit.TYPE
    assert envelope.payload.rating == 4


def test_rating_out_of_range_is_rejected():
    with pytest.raises(ValidationError):
        Envelope[InteractionSubmit].model_validate_json(
            SUBMIT_JSON.replace('"rating": 4', '"rating": 9')
        )
