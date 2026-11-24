from dcicflix_shared.config import BrokerServiceSettings


class Settings(BrokerServiceSettings):
    service_name: str = "recommender"
    models_dir: str = "/models"
    retrain_every_interactions: int = 100
    retrain_interval_s: float = 1800.0
