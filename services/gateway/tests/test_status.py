import pytest

from app.status import Phase, build_status, derive_phase
from dcicflix_shared.state import Curation, Progress, RecommenderState, SystemState


def make_state(curation: dict | None = None, recommender: dict | None = None, **catalog):
    return SystemState(
        curation=Curation(**(curation or {})),
        catalog=catalog or {},
        recommender=RecommenderState(**(recommender or {})),
    )


def test_empty_state_is_curating():
    state = SystemState()
    status = build_status(state)
    assert status.phase is Phase.CURATING
    assert status.features.browse
    assert not status.features.recommendations
    assert not status.features.interactions


@pytest.mark.parametrize("curation_status", ["pending", "running", "failed"])
def test_unfinished_curation_is_curating(curation_status):
    state = make_state(curation={"status": curation_status})
    assert derive_phase(state) is Phase.CURATING


def test_curating_message_includes_progress():
    state = make_state(
        curation={"status": "running", "progress": Progress(done=312, total=480)},
    )
    status = build_status(state)
    assert status.message == "Curando el catálogo (312/480)"
    assert status.curation.progress == pytest.approx(0.65)


def test_failed_curation_says_it_resumes_instead_of_showing_stale_progress():
    state = make_state(
        curation={"status": "failed", "progress": Progress(done=172, total=842)},
    )
    status = build_status(state)
    assert status.phase is Phase.CURATING
    assert status.message == "La curación se interrumpió y se reanuda sola en unos segundos"


def test_curation_done_without_trained_model_is_indexing():
    state = make_state(curation={"status": "done"}, active="clean", version="cur-1")
    status = build_status(state)
    assert status.phase is Phase.INDEXING
    assert status.features.translation
    assert not status.features.recommendations
    assert not status.features.chat


def test_model_trained_on_older_catalog_is_still_indexing():
    state = make_state(
        curation={"status": "done"},
        recommender={"status": "ready", "catalog_version": "cur-0"},
        active="clean",
        version="cur-1",
    )
    assert derive_phase(state) is Phase.INDEXING


def test_ready_state_with_a_dead_recommender_is_degraded_but_usable():
    state = make_state(
        curation={"status": "done"},
        recommender={"status": "ready", "catalog_version": "cur-1"},
        active="clean",
        version="cur-1",
    )

    status = build_status(state, recommender_alive=False)

    assert status.phase is Phase.DEGRADED
    assert status.features.recommendations
    assert status.features.interactions


def test_a_recommender_that_has_not_answered_yet_is_loading_not_degraded():
    state = make_state(
        curation={"status": "done"},
        recommender={"status": "ready", "catalog_version": "cur-1"},
        active="clean",
        version="cur-1",
    )

    status = build_status(state, recommender_alive=None)

    assert status.phase is Phase.INDEXING
    assert status.message == "Cargando el motor de recomendaciones"


def test_retraining_for_a_new_catalog_still_says_training():
    state = make_state(
        curation={"status": "done"},
        recommender={"status": "ready", "catalog_version": "cur-0"},
        active="clean",
        version="cur-1",
    )

    assert build_status(state).message == "Entrenando el motor de recomendaciones"


def test_a_dead_recommender_does_not_change_phases_before_ready():
    state = make_state(curation={"status": "done"}, active="clean", version="cur-1")

    assert derive_phase(state, recommender_alive=False) is Phase.INDEXING


def test_everything_current_is_ready():
    state = make_state(
        curation={"status": "done"},
        recommender={"status": "ready", "catalog_version": "cur-1"},
        active="clean",
        version="cur-1",
    )
    status = build_status(state)
    assert status.phase is Phase.READY
    assert all(status.features.model_dump().values())
