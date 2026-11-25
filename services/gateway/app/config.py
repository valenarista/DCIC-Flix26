from dcicflix_shared.config import BrokerServiceSettings


class Settings(BrokerServiceSettings):
    service_name: str = "gateway"
    recommender_url: str = "http://recommender:8000"
    raw_mongo_db: str = "peliculas-proyectos"
