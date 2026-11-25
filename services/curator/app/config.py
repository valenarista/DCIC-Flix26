from pydantic import Field

from dcicflix_shared.config import BrokerServiceSettings, LlmSettings


class Settings(BrokerServiceSettings, LlmSettings):
    service_name: str = "curator"
    raw_db: str = "peliculas-proyectos"
    # Tiene que coincidir con OLLAMA_NUM_PARALLEL: más pedidos que eso solo hacen cola.
    l01_concurrency: int = Field(default=2, ge=1, le=4)
    l01_text_limit: int | None = Field(default=None, ge=0)
    calibration_per_star: int = Field(default=20, ge=0)
