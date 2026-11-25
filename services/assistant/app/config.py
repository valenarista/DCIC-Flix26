from pydantic import Field

from dcicflix_shared.config import BaseServiceSettings, LlmSettings


class Settings(BaseServiceSettings, LlmSettings):
    service_name: str = "assistant"
    # Compartida por traducción y chat. Tiene que coincidir con OLLAMA_NUM_PARALLEL: más
    # pedidos que eso solo hacen cola en Ollama.
    llm_concurrency: int = Field(default=2, ge=1, le=4)
