from kafka import KafkaConsumer
def dispatch():
    consumer = KafkaConsumer("order.created")
    for message in consumer:
        print(message)
