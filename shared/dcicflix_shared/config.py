from pydantic import SecretStr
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


class LlmSettings(BaseSettings):
    """Para los servicios que usan el LLM (curator y assistant): se combina con las de
    arriba. Con `LLM_BASE_URL` y `LLM_API_KEY` se cambia a un proveedor externo
    compatible con OpenAI (D2)."""

    llm_base_url: str = "http://ollama:11434"
    llm_model: str = "llama3.2:3b"
    llm_api_key: SecretStr | None = None
    llm_timeout_s: float = 300
