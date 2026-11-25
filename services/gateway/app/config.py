from dcicflix_shared.config import BrokerServiceSettings


class Settings(BrokerServiceSettings):
    service_name: str = "gateway"
    recommender_url: str = "http://recommender:8000"
    assistant_url: str = "http://assistant:8000"
    raw_mongo_db: str = "peliculas-proyectos"
