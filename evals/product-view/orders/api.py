from fastapi import FastAPI
from kafka import KafkaProducer
app = FastAPI()
producer = KafkaProducer()
@app.post("/api/orders")
def create_order():
    producer.send("order.created", b"42")
    return {"id": 42}

@app.get("/health")
def live():
    return "OK"
