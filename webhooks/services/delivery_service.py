
import json
import time

import httpx

from .signature_service import generate_signature
from .pinned_transport import PinnedIPTransport


REQUEST_TIMEOUT = 5.0
MAX_RESPONSE_LENGTH = 10_000


def send_webhook(delivery):
    """
    Send a signed HTTP POST request using a DNS-pinned transport.

    Database updates and retry handling are managed by the worker.
    """

    event = delivery.event
    endpoint = delivery.endpoint

    payload = {
        "id": str(event.id),
        "type": event.event_type,
        "created_at": event.created_at.isoformat(),
        "data": event.payload,
    }

    body = json.dumps(
        payload,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")

    signature_data = generate_signature(
        payload=body,
        secret=endpoint.secret,
    )

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ReliableWebhookService/1.0",
        "X-Webhook-Event": event.event_type,
        "X-Webhook-Delivery": str(delivery.id),
        "X-Webhook-Attempt": str(delivery.attempts),
        "X-Webhook-Timestamp": signature_data["timestamp"],
        "X-Webhook-Signature": signature_data["signature"],
    }

    start_time = time.perf_counter()

    try:
        with httpx.Client(
            transport=PinnedIPTransport(timeout=REQUEST_TIMEOUT),
            timeout=REQUEST_TIMEOUT,
            follow_redirects=False,
        ) as client:
            response = client.post(
                endpoint.url,
                content=body,
                headers=headers,
            )

        duration_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        success = 200 <= response.status_code < 300

        return {
            "success": success,
            "status_code": response.status_code,
            "response_body": response.text[:MAX_RESPONSE_LENGTH],
            "error_message": (
                "" if success
                else f"Endpoint returned HTTP {response.status_code}"
            ),
            "duration_ms": duration_ms,
        }

    except httpx.TimeoutException:
        duration_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        return {
            "success": False,
            "status_code": None,
            "response_body": "",
            "error_message": "Request timed out.",
            "duration_ms": duration_ms,
        }

    except httpx.RequestError as error:
        duration_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        return {
            "success": False,
            "status_code": None,
            "response_body": "",
            "error_message": str(error)[:MAX_RESPONSE_LENGTH],
            "duration_ms": duration_ms,
        }
