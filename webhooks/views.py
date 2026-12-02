
from django.http import JsonResponse

from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from .permissions import HasAPIKey
from .serializers import WebhookEndpointUpdateSerializer
from .models import WebhookEndpoint
from .serializers import (
    WebhookEndpointCreateSerializer,
    WebhookEndpointSerializer,
    WebhookEndpointUpdateSerializer,
    EventCreateSerializer,
    DeliveryHistorySerializer,
    DeliveryListSerializer,
)
from django.db import transaction, IntegrityError
from django.utils import timezone
from rest_framework.views import APIView

from .models import Event, Delivery
from .serializers import EventCreateSerializer

from django.shortcuts import get_object_or_404
from django.db.models import Count, Sum, Q

from django.db import connection
from django.views.decorators.http import require_GET




@require_GET
def health_check(request):
    try:
        connection.ensure_connection()

        return JsonResponse({
            "status": "healthy",
            "database": "connected",
            "service": "Reliable Webhook Delivery Service",
        })

    except Exception:
        return JsonResponse(
            {
                "status": "unhealthy",
                "database": "disconnected",
                "service": "Reliable Webhook Delivery Service",
            },
            status=503,
        )

class WebhookEndpointListCreateView(generics.ListCreateAPIView):
    permission_classes = [HasAPIKey]
    queryset = WebhookEndpoint.objects.all().order_by("-created_at")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return WebhookEndpointCreateSerializer

        return WebhookEndpointSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        endpoint = serializer.save()

        response_data = WebhookEndpointSerializer(endpoint).data
        response_data["secret"] = endpoint.secret

        return Response(
            response_data,
            status=status.HTTP_201_CREATED
        )

class WebhookEndpointDetailView(generics.RetrieveAPIView):
    
    queryset = WebhookEndpoint.objects.all()
    serializer_class = WebhookEndpointSerializer
    permission_classes = [HasAPIKey]


class WebhookEndpointDeactivateView(APIView):
    
    permission_classes = [HasAPIKey]

    def patch(self, request, pk):
        try:
            endpoint = WebhookEndpoint.objects.get(pk=pk)
        except WebhookEndpoint.DoesNotExist:
            return Response(
                {"error": "Endpoint not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = WebhookEndpointUpdateSerializer(
            endpoint,
            data=request.data,
            partial=True
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response({
            "message": "Endpoint status updated.",
            "id": endpoint.id,
            "is_active": endpoint.is_active
        })
        



class EventPublishView(APIView):
    permission_classes = [HasAPIKey]

    def post(self, request):
        serializer = EventCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event_type = serializer.validated_data["event_type"]
        payload = serializer.validated_data["payload"]

        # Read the idempotency key from the request header.
        idempotency_key = request.headers.get("Idempotency-Key")

        if idempotency_key is not None:
            idempotency_key = idempotency_key.strip()

            if not idempotency_key or len(idempotency_key) > 255:
                return Response(
                    {"error": "Invalid Idempotency-Key."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        with transaction.atomic():

            # Check whether this event was already published.
            if idempotency_key:
                existing_event = Event.objects.filter(
                    idempotency_key=idempotency_key
                ).first()

                if existing_event:
                    if (
                        existing_event.event_type != event_type
                        or existing_event.payload != payload
                    ):
                        return Response(
                            {
                                "error": (
                                    "This Idempotency-Key was already "
                                    "used with different event data."
                                )
                            },
                            status=status.HTTP_409_CONFLICT
                        )

                    return Response(
                        {
                            "message": "Event already published.",
                            "event_id": str(existing_event.id),
                            "duplicate": True,
                            "delivery_count": existing_event.deliveries.count(),
                        },
                        status=status.HTTP_200_OK
                    )

            # Create the event.
            try:
                with transaction.atomic():
                    event = Event.objects.create(
                        event_type=event_type,
                        payload=payload,
                        idempotency_key=idempotency_key,
                    )

            except IntegrityError:
                # Handles two simultaneous requests using the same key.
                if not idempotency_key:
                    raise

                existing_event = Event.objects.get(
                    idempotency_key=idempotency_key
                )

                if (
                    existing_event.event_type != event_type
                    or existing_event.payload != payload
                ):
                    return Response(
                        {"error": "Idempotency-Key already used with different event data."},
                        status=status.HTTP_409_CONFLICT
                    )

                return Response(
                    {
                        "message": "Event already published.",
                        "event_id": str(existing_event.id),
                        "duplicate": True,
                        "delivery_count": existing_event.deliveries.count(),
                    },
                    status=status.HTTP_200_OK
                )

            # Find active endpoints subscribed to this event
            # or subscribed to all events using "*".
            matching_endpoints = WebhookEndpoint.objects.filter(
                Q(
                    subscribed_events__contains=[event_type]
                ) |
                Q(
                    subscribed_events__contains=["*"]
                ),
                is_active=True,
            )

            # Create one delivery job for each matching endpoint.
            now = timezone.now()

            deliveries = [
                Delivery(
                    event=event,
                    endpoint=endpoint,
                    status=Delivery.Status.PENDING,
                    next_attempt_at=now,
                )
                for endpoint in matching_endpoints
            ]

            Delivery.objects.bulk_create(deliveries)

        return Response(
            {
                "message": "Event published successfully.",
                "event_id": str(event.id),
                "event_type": event.event_type,
                "duplicate": False,
                "delivery_count": len(matching_endpoints),
            },
            status=status.HTTP_201_CREATED
        )


class DeliveryReplayView(APIView):
    permission_classes = [HasAPIKey]

    def post(self, request, pk):
        with transaction.atomic():
            delivery = get_object_or_404(
                Delivery.objects.select_for_update(),
                pk=pk,
            )

            if delivery.status != Delivery.Status.DEAD:
                return Response(
                    {
                        "error": "Only dead deliveries can be replayed.",
                        "current_status": delivery.status,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            delivery.status = Delivery.Status.PENDING
            delivery.attempts_in_cycle = 0
            delivery.next_attempt_at = timezone.now()
            delivery.locked_until = None
            delivery.last_error = ""

            delivery.save(
                update_fields=[
                    "status",
                    "attempts_in_cycle",
                    "next_attempt_at",
                    "locked_until",
                    "last_error",
                    "updated_at",
                ]
            )

        return Response(
            {
                "message": "Delivery replayed successfully.",
                "delivery_id": delivery.id,
                "status": delivery.status,
                "lifetime_attempts": delivery.attempts,
                "attempts_in_cycle": delivery.attempts_in_cycle,
            },
            status=status.HTTP_200_OK,
        )
        

class DeliveryListView(generics.ListAPIView):
    permission_classes = [HasAPIKey]
    serializer_class = DeliveryListSerializer

    queryset = (
        Delivery.objects
        .select_related("event", "endpoint")
        .order_by("-created_at")
    )


class DeliveryDetailView(generics.RetrieveAPIView):
    permission_classes = [HasAPIKey]
    serializer_class = DeliveryHistorySerializer

    queryset = (
        Delivery.objects
        .select_related("event", "endpoint")
        .prefetch_related("attempt_history")
    )


class DeliveryStatsView(APIView):
    permission_classes = [HasAPIKey]

    def get(self, request):
        stats = Delivery.objects.aggregate(
            total=Count("id"),
            pending=Count(
                "id",
                filter=Q(status=Delivery.Status.PENDING),
            ),
            processing=Count(
                "id",
                filter=Q(status=Delivery.Status.PROCESSING),
            ),
            succeeded=Count(
                "id",
                filter=Q(status=Delivery.Status.SUCCEEDED),
            ),
            dead=Count(
                "id",
                filter=Q(status=Delivery.Status.DEAD),
            ),
            total_attempts=Sum("attempts"),
        )

        stats["total_attempts"] = stats["total_attempts"] or 0

        return Response(stats, status=status.HTTP_200_OK)
