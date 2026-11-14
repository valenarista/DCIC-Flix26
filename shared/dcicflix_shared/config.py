from pydantic_settings import BaseSettings


class BaseServiceSettings(BaseSettings):
    """Configuración común. Cada servicio la extiende en su `app/config.py`."""

    service_name: str
    log_level: str = "INFO"
    mongo_uri: str
    mongo_db: str = "dcicflix"


class BrokerServiceSettings(BaseServiceSettings):
    """Para los servicios que hablan con RabbitMQ (el assistant no)."""

    rabbitmq_url: str
