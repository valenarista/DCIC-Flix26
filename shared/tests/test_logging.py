import logging

import pytest

from dcicflix_shared.logging import setup_logging


@pytest.fixture
def configured_logging():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    setup_logging("test", "INFO")
    yield logging.getLogger("aiormq.connection")
    root.handlers[:] = handlers
    root.setLevel(level)


def record(message: str) -> logging.LogRecord:
    return logging.LogRecord("aiormq.connection", logging.ERROR, __file__, 1, message, (), None)


def test_drops_aiormq_transport_errors_while_the_broker_starts(configured_logging):
    assert not configured_logging.filter(record("error when creating transport: %r"))


def test_keeps_other_aiormq_errors(configured_logging):
    assert configured_logging.filter(record('Unexpected connection close from remote "%s"'))


def test_hides_httpx_requests_but_keeps_its_warnings(configured_logging):
    httpx_logger = logging.getLogger("httpx")
    assert not httpx_logger.isEnabledFor(logging.INFO)
    assert httpx_logger.isEnabledFor(logging.WARNING)


def test_does_not_stack_filters_when_called_twice(configured_logging):
    setup_logging("test", "INFO")
    assert len(configured_logging.filters) == 1
