import os

import pytest

# app.main instancia Settings al importarse: alcanza con valores de relleno, los tests
# no se conectan a nada salvo a MONGO_TEST_URI cuando está definida.
os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017")
os.environ.setdefault("RABBITMQ_URL", "amqp://localhost:5672/")


@pytest.fixture
def anyio_backend():
    return "asyncio"
