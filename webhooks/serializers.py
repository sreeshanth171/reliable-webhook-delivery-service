from rest_framework import serializers
from .models import (
    WebhookEndpoint,
    Event,
    Delivery,
    DeliveryAttempt,
)
from .services.security_service import validate_endpoint_url



class WebhookEndpointCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookEndpoint
        fields = ["name", "url", "subscribed_events"]

    def validate_url(self, value):
        is_valid, error_message = validate_endpoint_url(value)

        if not is_valid:
            raise serializers.ValidationError(error_message)

        return value

    def validate_subscribed_events(self, value):
        if not isinstance(value, list) or not value:
            raise serializers.ValidationError(
                "At least one event subscription is required."
            )

        if not all(isinstance(event, str) and event.strip() for event in value):
            raise serializers.ValidationError(
                "Each subscribed event must be a non-empty string."
            )

        return value


class WebhookEndpointSerializer(serializers.ModelSerializer):

    class Meta:
        model = WebhookEndpoint
        fields = [
            "id",
            "name",
            "url",
            "subscribed_events",
            "is_active",
            "created_at",
        ]
        
        
class WebhookEndpointUpdateSerializer(serializers.ModelSerializer):
    
    class Meta:
        model = WebhookEndpoint
        fields = ["is_active"]
        

class EventCreateSerializer(serializers.Serializer):
    event_type = serializers.CharField(max_length=255)
    payload = serializers.JSONField()

    def validate_event_type(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Event type cannot be empty."
            )

        return value

    def validate_payload(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError(
                "Payload must be a JSON object."
            )

        return value



class DeliveryAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryAttempt
        fields = [
            "id",
            "attempt_number",
            "status_code",
            "response_body",
            "error_message",
            "duration_ms",
            "attempted_at",
        ]


class DeliveryHistorySerializer(serializers.ModelSerializer):
    event_id = serializers.UUIDField(source="event.id", read_only=True)
    event_type = serializers.CharField(source="event.event_type", read_only=True)
    endpoint_name = serializers.CharField(source="endpoint.name", read_only=True)

    attempts_history = DeliveryAttemptSerializer(
    source="attempt_history",
    many=True,
    read_only=True,
)

    class Meta:
        model = Delivery
        fields = [
            "id",
            "event_id",
            "event_type",
            "endpoint_name",
            "status",
            "attempts",
            "attempts_in_cycle",
            "next_attempt_at",
            "locked_until",
            "last_error",
            "created_at",
            "updated_at",
            "attempts_history",
        ]


class DeliveryListSerializer(serializers.ModelSerializer):
    event_type = serializers.CharField(source="event.event_type", read_only=True)
    endpoint_name = serializers.CharField(source="endpoint.name", read_only=True)

    class Meta:
        model = Delivery
        fields = [
            "id",
            "event_type",
            "endpoint_name",
            "status",
            "attempts",
            "created_at",
            "updated_at",
        ]
