
import random
from datetime import timedelta

from django.utils import timezone


BASE_DELAY_SECONDS = 5
MAX_DELAY_SECONDS = 3600
MAX_ATTEMPTS = 8


def calculate_retry_delay(attempt_number):
    """
    Calculate exponential backoff with jitter.

    Attempt 1: approximately 5 seconds
    Attempt 2: approximately 10 seconds
    Attempt 3: approximately 20 seconds
    """

    exponential_delay = BASE_DELAY_SECONDS * (2 ** (attempt_number - 1))

    capped_delay = min(
        exponential_delay,
        MAX_DELAY_SECONDS,
    )

    jitter = random.uniform(0, capped_delay * 0.2)

    return capped_delay + jitter


def schedule_retry(delivery):
    """
    Schedule the next retry or mark the delivery as dead
    after the maximum attempts in the current cycle.
    """

    if delivery.attempts_in_cycle >= MAX_ATTEMPTS:
        delivery.status = delivery.Status.DEAD
        delivery.next_attempt_at = None
        delivery.locked_until = None

        delivery.save(
            update_fields=[
                "status",
                "next_attempt_at",
                "locked_until",
                "updated_at",
            ]
        )

        return False

    delay = calculate_retry_delay(delivery.attempts_in_cycle)

    delivery.status = delivery.Status.PENDING
    delivery.next_attempt_at = (
        timezone.now() + timedelta(seconds=delay)
    )
    delivery.locked_until = None

    delivery.save(
        update_fields=[
            "status",
            "next_attempt_at",
            "locked_until",
            "updated_at",
        ]
    )

    return True
