
import hashlib
import hmac
import time


def generate_signature(payload: bytes, secret: str):
    """
    Generate an HMAC-SHA256 signature for a webhook payload.
    """

    timestamp = str(int(time.time()))

    signed_payload = timestamp.encode("utf-8") + b"." + payload

    signature = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    return {
        "timestamp": timestamp,
        "signature": f"sha256={signature}",
    }


def verify_signature(
    payload: bytes,
    secret: str,
    timestamp: str,
    signature: str,
    tolerance_seconds: int = 300,
):
    """
    Verify a webhook signature and reject stale timestamps.
    """

    try:
        timestamp_value = int(timestamp)
    except (TypeError, ValueError):
        return False

    if abs(int(time.time()) - timestamp_value) > tolerance_seconds:
        return False

    signed_payload = timestamp.encode("utf-8") + b"." + payload

    expected_signature = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    expected_header = f"sha256={expected_signature}"

    return hmac.compare_digest(
        expected_header,
        signature,
    )
