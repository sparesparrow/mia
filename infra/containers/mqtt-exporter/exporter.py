"""Small MQTT message and broker-health exporter for Prometheus."""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from urllib.parse import urlparse

import paho.mqtt.client as mqtt
from prometheus_client import Counter, Gauge, start_http_server

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("mia-mqtt-exporter")

BROKER = os.getenv("MQTT_BROKER", "mqtt://mqtt-broker:1883")
TOPICS = [topic.strip() for topic in os.getenv("MQTT_TOPICS", "mia/#").split(",") if topic.strip()]
PORT = int(os.getenv("PROMETHEUS_PORT", "9234"))

MESSAGES = Counter("mia_mqtt_messages_total", "MQTT messages received", ["topic"])
BROKER_UP = Gauge("mia_mqtt_broker_up", "Whether the MQTT broker connection is established")

stopping = threading.Event()


def broker_address(value: str) -> tuple[str, int]:
    parsed = urlparse(value if "://" in value else f"mqtt://{value}")
    return parsed.hostname or "localhost", parsed.port or 1883


def on_connect(client, userdata, flags, reason_code, properties):
    if getattr(reason_code, "is_failure", False):
        BROKER_UP.set(0)
        logger.error("MQTT connection refused: %s", reason_code)
        return
    BROKER_UP.set(1)
    for topic in TOPICS:
        client.subscribe(topic)
        logger.info("Subscribed to %s", topic)


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    BROKER_UP.set(0)
    logger.warning("MQTT disconnected: %s", reason_code)


def on_message(client, userdata, message):
    MESSAGES.labels(topic=message.topic).inc()


def stop(signum, frame):
    stopping.set()


def main():
    host, port = broker_address(BROKER)
    start_http_server(PORT)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mia-prometheus-mqtt-exporter")
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(host, port, keepalive=30)
    client.loop_start()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    logger.info("Exporting MQTT metrics on :%s; broker=%s:%s", PORT, host, port)
    try:
        while not stopping.wait(1):
            pass
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
