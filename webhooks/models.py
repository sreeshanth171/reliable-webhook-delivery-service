
import uuid
import secrets

from django.db import models


def generate_endpoint_secret():
    return secrets.token_urlsafe(32)


class WebhookEndpoint(models.Model):
    name = models.CharField(max_length=255)

    url = models.URLField(max_length=2048)

    secret = models.CharField(
        max_length=255,
        default=generate_endpoint_secret
    )

    subscribed_events = models.JSONField(default=list)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Event(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    event_type = models.CharField(max_length=255)

    payload = models.JSONField()

    idempotency_key = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.event_type


class Delivery(models.Model):

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        SUCCEEDED = "succeeded", "Succeeded"
        DEAD = "dead", "Dead"

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="deliveries"
    )

    endpoint = models.ForeignKey(
        WebhookEndpoint,
        on_delete=models.PROTECT,
        related_name="deliveries"
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING
    )

    attempts = models.PositiveIntegerField(default=0)
    
    attempts_in_cycle = models.PositiveIntegerField(default=0)

    next_attempt_at = models.DateTimeField(null=True, blank=True)

    locked_until = models.DateTimeField(null=True, blank=True)

    last_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "endpoint"],
                name="unique_event_endpoint_delivery"
            )
        ]

        indexes = [
            models.Index(
                fields=["status", "next_attempt_at"],
                name="delivery_ready_idx"
            ),
            models.Index(
                fields=["status", "locked_until"],
                name="delivery_lease_idx"
            )
        ]

    def __str__(self):
        return f"{self.event.event_type} -> {self.endpoint.name}"


class DeliveryAttempt(models.Model):

    delivery = models.ForeignKey(
        Delivery,
        on_delete=models.CASCADE,
        related_name="attempt_history"
    )

    attempt_number = models.PositiveIntegerField()

    status_code = models.PositiveSmallIntegerField(
        null=True,
        blank=True
    )

    response_body = models.TextField(blank=True)

    error_message = models.TextField(blank=True)

    duration_ms = models.PositiveIntegerField(default=0)

    attempted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["attempt_number"]

        constraints = [
            models.UniqueConstraint(
                fields=["delivery", "attempt_number"],
                name="unique_delivery_attempt_number"
            )
        ]

    def __str__(self):
        return f"Attempt {self.attempt_number} - Delivery {self.delivery_id}"



