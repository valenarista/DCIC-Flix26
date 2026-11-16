import os

# app.main instancia Settings al importarse: alcanza con valores de relleno, los tests
# no se conectan a nada.
os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017")
os.environ.setdefault("RABBITMQ_URL", "amqp://localhost:5672/")
