from dcicflix_shared.config import BrokerServiceSettings


class Settings(BrokerServiceSettings):
    service_name: str = "ingest-worker"
