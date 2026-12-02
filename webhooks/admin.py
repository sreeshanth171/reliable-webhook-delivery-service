from django.contrib import admin
from .models import (
    WebhookEndpoint,
    Event,
    Delivery,
    DeliveryAttempt,
)


@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(admin.ModelAdmin):
    list_display = ("name", "url", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "url")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("id", "event_type", "created_at")
    search_fields = ("event_type",)


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "event",
        "endpoint",
        "status",
        "attempts",
        "created_at",
    )
    list_filter = ("status",)


@admin.register(DeliveryAttempt)
class DeliveryAttemptAdmin(admin.ModelAdmin):
    list_display = (
        "delivery",
        "attempt_number",
        "status_code",
        "duration_ms",
        "attempted_at",
    )