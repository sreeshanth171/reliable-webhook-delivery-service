
import os
import uuid

from locust import HttpUser, task, between

API_KEY = os.getenv("API_KEY")

if not API_KEY:
    raise RuntimeError("API_KEY environment variable is missing.")


class WebhookAPIUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.headers = {
            "X-API-Key": API_KEY,
        }

    @task(3)
    def health_check(self):
        self.client.get(
            "/api/health/",
            name="/api/health/",
        )

    @task(2)
    def delivery_stats(self):
        self.client.get(
            "/api/stats/",
            headers=self.headers,
            name="/api/stats/",
        )

    @task(5)
    def publish_event(self):
        event_data = {
            "event_type": "load.test",
            "payload": {
                "order_id": str(uuid.uuid4()),
                "amount": 2500,
                "currency": "INR",
            },
        }

        headers = {
            **self.headers,
            "Idempotency-Key": str(uuid.uuid4()),
        }

        self.client.post(
            "/api/events/",
            json=event_data,
            headers=headers,
            name="/api/events/",
        )
