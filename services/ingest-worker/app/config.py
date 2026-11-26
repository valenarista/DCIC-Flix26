from dcicflix_shared.config import BrokerServiceSettings


class Settings(BrokerServiceSettings):
    service_name: str = "ingest-worker"
    prefetch: int = 10
    retry_delay_s: float = 2.0
    curation_poll_s: float = 2.0
    dead_letter_check_s: float = 60.0
