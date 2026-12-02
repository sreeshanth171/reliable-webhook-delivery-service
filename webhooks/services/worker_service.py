
import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from webhooks.models import Delivery, DeliveryAttempt
from webhooks.services.delivery_service import send_webhook
from webhooks.services.retry_service import schedule_retry


logger = logging.getLogger(__name__)

LEASE_DURATION_SECONDS = 30


def claim_delivery():
    now = timezone.now()

    with transaction.atomic():
        delivery = (
            Delivery.objects
            .select_for_update(skip_locked=True)
            .filter(
                Q(
                    status=Delivery.Status.PENDING,
                    next_attempt_at__lte=now,
                )
                |
                Q(
                    status=Delivery.Status.PROCESSING,
                    locked_until__lte=now,
                )
            )
            .order_by("created_at")
            .first()
        )

        if delivery is None:
            return None

        delivery.status = Delivery.Status.PROCESSING
        delivery.attempts += 1
        delivery.attempts_in_cycle += 1
        delivery.locked_until = now + timedelta(
            seconds=LEASE_DURATION_SECONDS
        )

        delivery.save(
            update_fields=[
                "status",
                "attempts",
                "attempts_in_cycle",
                "locked_until",
                "updated_at",
            ]
        )

        logger.info(
            "Delivery claimed | delivery_id=%s | lifetime_attempt=%s | cycle_attempt=%s",
            delivery.id,
            delivery.attempts,
            delivery.attempts_in_cycle,
        )

        return delivery.id


def process_delivery(delivery_id):
    delivery = Delivery.objects.select_related(
        "event",
        "endpoint",
    ).get(pk=delivery_id)

    result = send_webhook(delivery)

    with transaction.atomic():
        delivery = Delivery.objects.select_for_update().get(
            pk=delivery_id
        )

        if delivery.status != Delivery.Status.PROCESSING:
            logger.warning(
                "Delivery no longer processing | delivery_id=%s",
                delivery_id,
            )
            return

        DeliveryAttempt.objects.create(
            delivery=delivery,
            attempt_number=delivery.attempts,
            status_code=result["status_code"],
            response_body=result["response_body"],
            error_message=result["error_message"],
            duration_ms=result["duration_ms"],
        )

        if result["success"]:
            delivery.status = Delivery.Status.SUCCEEDED
            delivery.last_error = ""
            delivery.next_attempt_at = None
            delivery.locked_until = None

            delivery.save(
                update_fields=[
                    "status",
                    "last_error",
                    "next_attempt_at",
                    "locked_until",
                    "updated_at",
                ]
            )

            logger.info(
                "HTTP delivery succeeded | delivery_id=%s | "
                "lifetime_attempt=%s | cycle_attempt=%s | status_code=%s",
                delivery.id,
                delivery.attempts,
                delivery.attempts_in_cycle,
                result["status_code"],
            )

        else:
            delivery.last_error = result["error_message"]
            delivery.save(
                update_fields=["last_error", "updated_at"]
            )

            retry_scheduled = schedule_retry(delivery)

            if retry_scheduled:
                logger.warning(
                    "Delivery failed; retry scheduled | "
                    "delivery_id=%s | lifetime_attempt=%s | "
                    "cycle_attempt=%s | error=%s | next_attempt_at=%s",
                    delivery.id,
                    delivery.attempts,
                    delivery.attempts_in_cycle,
                    result["error_message"],
                    delivery.next_attempt_at,
                )
            else:
                logger.error(
                    "Delivery moved to dead-letter queue | "
                    "delivery_id=%s | lifetime_attempts=%s | "
                    "cycle_attempts=%s | error=%s",
                    delivery.id,
                    delivery.attempts,
                    delivery.attempts_in_cycle,
                    result["error_message"],
                )


def process_one_delivery():
    delivery_id = claim_delivery()

    if delivery_id is None:
        return False

    process_delivery(delivery_id)

    return True
