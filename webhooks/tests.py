
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase
from .models import Event, Delivery, DeliveryAttempt, WebhookEndpoint
from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone
import queue
import threading

from django.db import connection, transaction, close_old_connections
from django.test import TransactionTestCase
from django.test import SimpleTestCase
from webhooks.services.signature_service import (
    generate_signature,
    verify_signature,
)
import json
import httpx

from types import SimpleNamespace
from webhooks.services.delivery_service import send_webhook

from unittest.mock import patch
import socket

import ssl
import unittest.mock








@override_settings(API_KEY="test-api-key")
class WebhookEndpointAPITests(APITestCase):

    def setUp(self):
        self.client.credentials(HTTP_X_API_KEY="test-api-key")

        self.endpoint = WebhookEndpoint.objects.create(
            name="Test E-commerce App",
            url="https://example.com/webhooks",
            subscribed_events=["order.created", "payment.completed"],
        )

    # 1. Authentication tests

    def test_request_without_api_key_is_rejected(self):
        self.client.credentials()

        response = self.client.get("/api/endpoints/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_request_with_invalid_api_key_is_rejected(self):
        self.client.credentials(HTTP_X_API_KEY="wrong-key")

        response = self.client.get("/api/endpoints/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    # 2. Endpoint listing

    def test_list_endpoints(self):
        response = self.client.get("/api/endpoints/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    # 3. Endpoint creation

    def test_create_endpoint(self):
        data = {
            "name": "Payment Service",
            "url": "https://example.com/payment",
            "subscribed_events": ["payment.completed"],
        }

        response = self.client.post(
            "/api/endpoints/",
            data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(WebhookEndpoint.objects.count(), 2)
        self.assertIn("secret", response.data)

    def test_create_endpoint_without_subscriptions_is_rejected(self):
        data = {
            "name": "Invalid Service",
            "url": "https://example.com/webhook",
            "subscribed_events": [],
        }

        response = self.client.post(
            "/api/endpoints/",
            data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(WebhookEndpoint.objects.count(), 1)

    # 4. Endpoint retrieval

    def test_retrieve_endpoint(self):
        response = self.client.get(
            f"/api/endpoints/{self.endpoint.id}/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "Test E-commerce App")
        self.assertNotIn("secret", response.data)

    def test_retrieve_nonexistent_endpoint_returns_404(self):
        response = self.client.get("/api/endpoints/99999/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # 5. Endpoint deactivation

    def test_deactivate_endpoint(self):
        response = self.client.patch(
            f"/api/endpoints/{self.endpoint.id}/deactivate/",
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.endpoint.refresh_from_db()

        self.assertFalse(self.endpoint.is_active)

    def test_deactivate_nonexistent_endpoint_returns_404(self):
        response = self.client.patch(
            "/api/endpoints/99999/deactivate/",
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_invalid_deactivation_data_returns_400(self):
        response = self.client.patch(
            f"/api/endpoints/{self.endpoint.id}/deactivate/",
            {"is_active": "not-a-boolean"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)



@override_settings(API_KEY="test-api-key")
class EventPublishingTests(APITestCase):

    def setUp(self):
        self.client.credentials(
            HTTP_X_API_KEY="test-api-key"
        )

        self.headers = {
            "HTTP_IDEMPOTENCY_KEY": "test-order-101"
        }

        self.endpoint1 = WebhookEndpoint.objects.create(
            name="Store A",
            url="https://example.com/store",
            subscribed_events=["order.created"],
            is_active=True,
        )

        self.endpoint2 = WebhookEndpoint.objects.create(
            name="Analytics",
            url="https://example.com/analytics",
            subscribed_events=["*"],
            is_active=True,
        )

        self.endpoint3 = WebhookEndpoint.objects.create(
            name="Inactive Store",
            url="https://example.com/inactive",
            subscribed_events=["order.created"],
            is_active=False,
        )

        self.event_data = {
            "event_type": "order.created",
            "payload": {
                "order_id": 101,
                "amount": 2500,
                "currency": "INR",
            },
        }

    # 1. Event publishing and subscription matching

    def test_publish_event_creates_delivery_jobs(self):
        response = self.client.post(
            "/api/events/",
            self.event_data,
            format="json",
            **self.headers,
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data["duplicate"])
        self.assertEqual(response.data["delivery_count"], 2)

        self.assertEqual(Event.objects.count(), 1)
        self.assertEqual(Delivery.objects.count(), 2)

        created_endpoint_ids = set(
            Delivery.objects.values_list("endpoint_id", flat=True)
        )

        self.assertEqual(
            created_endpoint_ids,
            {self.endpoint1.id, self.endpoint2.id},
        )

        self.assertNotIn(self.endpoint3.id, created_endpoint_ids)

    def test_exact_subscription_creates_delivery(self):
        self.endpoint2.is_active = False
        self.endpoint2.save()

        response = self.client.post(
            "/api/events/",
            self.event_data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["delivery_count"], 1)

        delivery = Delivery.objects.get()
        self.assertEqual(delivery.endpoint_id, self.endpoint1.id)

    def test_wildcard_subscription_matches_any_event(self):
        data = {
            "event_type": "user.registered",
            "payload": {"user_id": 50},
        }

        response = self.client.post(
            "/api/events/",
            data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["delivery_count"], 1)

        delivery = Delivery.objects.get()
        self.assertEqual(delivery.endpoint_id, self.endpoint2.id)

    def test_inactive_endpoints_do_not_receive_deliveries(self):
        self.endpoint1.is_active = False
        self.endpoint1.save()

        self.endpoint2.is_active = False
        self.endpoint2.save()

        response = self.client.post(
            "/api/events/",
            self.event_data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["delivery_count"], 0)
        self.assertEqual(Delivery.objects.count(), 0)

    # 2. Idempotency tests

    def test_duplicate_event_does_not_create_new_records(self):
        first_response = self.client.post(
            "/api/events/",
            self.event_data,
            format="json",
            **self.headers,
        )

        second_response = self.client.post(
            "/api/events/",
            self.event_data,
            format="json",
            **self.headers,
        )

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second_response.status_code, status.HTTP_200_OK)

        self.assertTrue(second_response.data["duplicate"])

        self.assertEqual(
            first_response.data["event_id"],
            second_response.data["event_id"],
        )

        self.assertEqual(Event.objects.count(), 1)
        self.assertEqual(Delivery.objects.count(), 2)

    def test_same_idempotency_key_with_different_payload_returns_409(self):
        self.client.post(
            "/api/events/",
            self.event_data,
            format="json",
            **self.headers,
        )

        conflicting_data = {
            "event_type": "order.created",
            "payload": {
                "order_id": 999,
                "amount": 5000,
                "currency": "INR",
            },
        }

        response = self.client.post(
            "/api/events/",
            conflicting_data,
            format="json",
            **self.headers,
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(Event.objects.count(), 1)
        self.assertEqual(Delivery.objects.count(), 2)

    # 3. Validation tests

    def test_event_without_matching_endpoint_creates_no_deliveries(self):
        self.endpoint2.is_active = False
        self.endpoint2.save()

        data = {
            "event_type": "user.registered",
            "payload": {"user_id": 50},
        }

        response = self.client.post(
            "/api/events/",
            data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["delivery_count"], 0)
        self.assertEqual(Delivery.objects.count(), 0)
        self.assertEqual(Event.objects.count(), 1)

    def test_invalid_payload_returns_400(self):
        data = {
            "event_type": "order.created",
            "payload": ["invalid", "payload"],
        }

        response = self.client.post(
            "/api/events/",
            data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Event.objects.count(), 0)
        self.assertEqual(Delivery.objects.count(), 0)

        
        

@override_settings(API_KEY="test-api-key")
class WorkerTests(APITestCase):

    def setUp(self):
        self.endpoint = WebhookEndpoint.objects.create(
            name="Worker Test Endpoint",
            url="https://example.com/webhook",
            subscribed_events=["order.created"],
        )

        self.event = Event.objects.create(
            event_type="order.created",
            payload={"order_id": 101},
        )

        self.delivery = Delivery.objects.create(
            event=self.event,
            endpoint=self.endpoint,
            status=Delivery.Status.PENDING,
            next_attempt_at=timezone.now() - timedelta(seconds=1),
        )

    def test_worker_claims_pending_delivery(self):
        from webhooks.services.worker_service import claim_delivery

        delivery_id = claim_delivery()

        self.assertEqual(delivery_id, self.delivery.id)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PROCESSING,
        )
        self.assertEqual(self.delivery.attempts, 1)
        self.assertIsNotNone(self.delivery.locked_until)

    @patch("webhooks.services.worker_service.send_webhook")
    def test_successful_delivery_is_recorded(self, mock_send):
        from webhooks.services.worker_service import process_one_delivery

        mock_send.return_value = {
            "success": True,
            "status_code": 200,
            "response_body": "Webhook received",
            "error_message": "",
            "duration_ms": 120,
        }

        processed = process_one_delivery()

        self.assertTrue(processed)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.SUCCEEDED,
        )
        self.assertEqual(self.delivery.attempts, 1)

        attempt = DeliveryAttempt.objects.get(
            delivery=self.delivery,
        )

        self.assertEqual(attempt.attempt_number, 1)
        self.assertEqual(attempt.status_code, 200)
        self.assertEqual(attempt.duration_ms, 120)

    @patch("webhooks.services.worker_service.send_webhook")
    def test_failed_delivery_is_scheduled_for_retry(self, mock_send):
        from webhooks.services.worker_service import process_one_delivery

        mock_send.return_value = {
            "success": False,
            "status_code": 500,
            "response_body": "Internal Server Error",
            "error_message": "Endpoint returned HTTP 500",
            "duration_ms": 200,
        }

        processed = process_one_delivery()

        self.assertTrue(processed)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PENDING,
        )
        self.assertEqual(self.delivery.attempts, 1)
        self.assertIsNotNone(self.delivery.next_attempt_at)
        self.assertIsNone(self.delivery.locked_until)

        self.assertTrue(
            DeliveryAttempt.objects.filter(
                delivery=self.delivery,
                attempt_number=1,
                status_code=500,
            ).exists()
        )

    @patch("webhooks.services.worker_service.send_webhook")
    def test_delivery_moves_to_dead_after_eighth_failure(self, mock_send):
        from webhooks.services.worker_service import process_one_delivery

        self.delivery.attempts = 7
        self.delivery.attempts_in_cycle = 7

        self.delivery.save(
            update_fields=["attempts", "attempts_in_cycle"]
        )

        mock_send.return_value = {
            "success": False,
            "status_code": 500,
            "response_body": "Internal Server Error",
            "error_message": "Endpoint returned HTTP 500",
            "duration_ms": 200,
        }

        processed = process_one_delivery()

        self.assertTrue(processed)

        self.delivery.refresh_from_db()

        self.assertEqual(self.delivery.attempts, 8)
        self.assertEqual(
            self.delivery.status,
            Delivery.Status.DEAD,
        )
        self.assertIsNone(self.delivery.next_attempt_at)
        self.assertIsNone(self.delivery.locked_until)

        self.assertTrue(
            DeliveryAttempt.objects.filter(
                delivery=self.delivery,
                attempt_number=8,
            ).exists()
        )

    def test_worker_reclaims_delivery_after_lease_expires(self):
        from webhooks.services.worker_service import claim_delivery

        self.delivery.status = Delivery.Status.PROCESSING
        self.delivery.attempts = 1
        self.delivery.locked_until = timezone.now() - timedelta(seconds=1)
        self.delivery.save()

        delivery_id = claim_delivery()

        self.assertEqual(delivery_id, self.delivery.id)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PROCESSING,
        )
        self.assertEqual(self.delivery.attempts, 2)

        self.assertGreater(
            self.delivery.locked_until,
            timezone.now(),
        )

    def test_worker_does_not_reclaim_delivery_with_active_lease(self):
        from webhooks.services.worker_service import claim_delivery

        self.delivery.status = Delivery.Status.PROCESSING
        self.delivery.attempts = 1
        self.delivery.locked_until = timezone.now() + timedelta(seconds=30)
        self.delivery.save()

        delivery_id = claim_delivery()

        self.assertIsNone(delivery_id)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PROCESSING,
        )
        self.assertEqual(self.delivery.attempts, 1)



class PostgreSQLConcurrencyTests(TransactionTestCase):

    def setUp(self):
        self.endpoint = WebhookEndpoint.objects.create(
            name="Concurrency Test Endpoint",
            url="https://example.com/webhook",
            subscribed_events=["order.created"],
        )

        self.event = Event.objects.create(
            event_type="order.created",
            payload={"order_id": 101},
        )

        self.delivery = Delivery.objects.create(
            event=self.event,
            endpoint=self.endpoint,
            status=Delivery.Status.PENDING,
            next_attempt_at=timezone.now() - timedelta(seconds=1),
        )

    def test_second_worker_skips_delivery_locked_by_first_worker(self):
        if (
            connection.vendor != "postgresql"
            or not connection.features.has_select_for_update_skip_locked
        ):
            self.skipTest(
                "This concurrency test requires PostgreSQL with SKIP LOCKED."
            )

        from webhooks.services.worker_service import claim_delivery

        results = queue.Queue()

        def second_worker():
            close_old_connections()

            try:
                result = claim_delivery()
                results.put(("result", result))
            except Exception as error:
                results.put(("error", error))
            finally:
                close_old_connections()

        with transaction.atomic():
            # Worker A locks the delivery row.
            Delivery.objects.select_for_update().get(
                pk=self.delivery.pk
            )

            # Worker B uses a separate database connection.
            worker = threading.Thread(target=second_worker)
            worker.start()
            worker.join(timeout=10)

            self.assertFalse(
                worker.is_alive(),
                "Second worker did not finish in time.",
            )

            result_type, result_value = results.get_nowait()

            if result_type == "error":
                raise result_value

            # Worker B must skip the row locked by Worker A.
            self.assertIsNone(result_value)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PENDING,
        )
        self.assertEqual(self.delivery.attempts, 0)




class SignatureServiceTests(SimpleTestCase):

    def setUp(self):
        self.secret = "test-webhook-secret"
        self.payload = b'{"event":"order.created","order_id":101}'

    def test_valid_signature_is_verified(self):
        with patch(
            "webhooks.services.signature_service.time.time",
            return_value=1700000000,
        ):
            result = generate_signature(self.payload, self.secret)

            is_valid = verify_signature(
                self.payload,
                self.secret,
                result["timestamp"],
                result["signature"],
            )

        self.assertTrue(is_valid)

    def test_modified_payload_fails_verification(self):
        with patch(
            "webhooks.services.signature_service.time.time",
            return_value=1700000000,
        ):
            result = generate_signature(self.payload, self.secret)

            is_valid = verify_signature(
                b'{"event":"order.created","order_id":999}',
                self.secret,
                result["timestamp"],
                result["signature"],
            )

        self.assertFalse(is_valid)

    def test_wrong_secret_fails_verification(self):
        with patch(
            "webhooks.services.signature_service.time.time",
            return_value=1700000000,
        ):
            result = generate_signature(self.payload, self.secret)

            is_valid = verify_signature(
                self.payload,
                "wrong-secret",
                result["timestamp"],
                result["signature"],
            )

        self.assertFalse(is_valid)

    def test_expired_timestamp_fails_verification(self):
        with patch(
            "webhooks.services.signature_service.time.time",
            return_value=1700000000,
        ):
            result = generate_signature(self.payload, self.secret)

        with patch(
            "webhooks.services.signature_service.time.time",
            return_value=1700001000,
        ):
            is_valid = verify_signature(
                self.payload,
                self.secret,
                result["timestamp"],
                result["signature"],
                tolerance_seconds=300,
            )

        self.assertFalse(is_valid)

    def test_invalid_timestamp_fails_verification(self):
        is_valid = verify_signature(
            self.payload,
            self.secret,
            "not-a-timestamp",
            "sha256=invalid",
        )

        self.assertFalse(is_valid)




class DeliveryServiceTests(SimpleTestCase):

    def setUp(self):
        self.event = SimpleNamespace(
            id="event-123",
            event_type="order.created",
            created_at=timezone.now(),
            payload={"order_id": 101},
        )

        self.endpoint = SimpleNamespace(
            url="https://example.com/webhook",
            secret="test-webhook-secret",
        )

        self.delivery = SimpleNamespace(
            id=42,
            attempts=1,
            event=self.event,
            endpoint=self.endpoint,
        )

    def get_mock_response(self, status_code=200, text="OK"):
        return SimpleNamespace(
            status_code=status_code,
            text=text,
        )

    @patch("webhooks.services.delivery_service.httpx.Client")
    def test_successful_http_delivery(self, mock_client):
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.return_value = self.get_mock_response(
            200, "Webhook received"
        )

        result = send_webhook(self.delivery)

        self.assertTrue(result["success"])
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(result["response_body"], "Webhook received")

        mock_post.assert_called_once()

    @patch("webhooks.services.delivery_service.httpx.Client")
    def test_http_request_contains_correct_payload(self, mock_client):
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.return_value = self.get_mock_response()

        send_webhook(self.delivery)

        args, kwargs = mock_post.call_args

        self.assertEqual(args[0], self.endpoint.url)

        payload = json.loads(kwargs["content"])

        self.assertEqual(payload["id"], "event-123")
        self.assertEqual(payload["type"], "order.created")
        self.assertEqual(payload["data"], {"order_id": 101})

        self.assertEqual(kwargs["headers"]["X-Webhook-Attempt"], "1")
        self.assertEqual(kwargs["headers"]["X-Webhook-Delivery"], "42")

        client_kwargs = mock_client.call_args.kwargs

        self.assertFalse(client_kwargs["follow_redirects"])
        self.assertEqual(client_kwargs["timeout"], 5.0)

    @patch("webhooks.services.delivery_service.httpx.Client")
    def test_request_contains_valid_hmac_signature(self, mock_client):
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.return_value = self.get_mock_response()

        send_webhook(self.delivery)

        kwargs = mock_post.call_args.kwargs

        is_valid = verify_signature(
            payload=kwargs["content"],
            secret=self.endpoint.secret,
            timestamp=kwargs["headers"]["X-Webhook-Timestamp"],
            signature=kwargs["headers"]["X-Webhook-Signature"],
        )

        self.assertTrue(is_valid)

    @patch("webhooks.services.delivery_service.httpx.Client")
    def test_non_success_http_response_is_failure(self, mock_client):
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.return_value = self.get_mock_response(
            500, "Internal Server Error"
        )

        result = send_webhook(self.delivery)

        self.assertFalse(result["success"])
        self.assertEqual(result["status_code"], 500)
        self.assertIn("500", result["error_message"])

    @patch("webhooks.services.delivery_service.httpx.Client")
    def test_request_timeout_is_handled(self, mock_client):
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.side_effect = httpx.TimeoutException(
            "Request timed out"
        )

        result = send_webhook(self.delivery)

        self.assertFalse(result["success"])
        self.assertIsNone(result["status_code"])
        self.assertEqual(result["error_message"], "Request timed out.")

    @patch("webhooks.services.delivery_service.httpx.Client")
    def test_connection_error_is_handled(self, mock_client):
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.side_effect = httpx.ConnectError(
            "Connection refused"
        )

        result = send_webhook(self.delivery)

        self.assertFalse(result["success"])
        self.assertIsNone(result["status_code"])
        self.assertIn("Connection refused", result["error_message"])




@override_settings(API_KEY="test-api-key")
class DeliveryReplayTests(APITestCase):

    def setUp(self):
        self.client.credentials(HTTP_X_API_KEY="test-api-key")

        self.endpoint = WebhookEndpoint.objects.create(
            name="Replay Test Endpoint",
            url="https://example.com/webhook",
            subscribed_events=["order.created"],
        )

        self.event = Event.objects.create(
            event_type="order.created",
            payload={"order_id": 101},
        )

        self.delivery = Delivery.objects.create(
            event=self.event,
            endpoint=self.endpoint,
            status=Delivery.Status.DEAD,
            attempts=8,
            attempts_in_cycle=8,
            next_attempt_at=None,
            locked_until=None,
            last_error="Endpoint returned HTTP 500",
        )

        self.attempt = DeliveryAttempt.objects.create(
            delivery=self.delivery,
            attempt_number=8,
            status_code=500,
            response_body="Internal Server Error",
            error_message="Endpoint returned HTTP 500",
            duration_ms=200,
        )

    def test_dead_delivery_can_be_replayed(self):
        response = self.client.post(
            f"/api/deliveries/{self.delivery.id}/replay/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PENDING,
        )
        self.assertEqual(self.delivery.attempts, 8)
        self.assertEqual(self.delivery.attempts_in_cycle, 0)
        self.assertIsNotNone(self.delivery.next_attempt_at)
        self.assertIsNone(self.delivery.locked_until)
        self.assertEqual(self.delivery.last_error, "")

    def test_replay_preserves_attempt_history(self):
        response = self.client.post(
            f"/api/deliveries/{self.delivery.id}/replay/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertEqual(
            DeliveryAttempt.objects.filter(
                delivery=self.delivery
            ).count(),
            1,
        )

        self.assertTrue(
            DeliveryAttempt.objects.filter(
                id=self.attempt.id,
                attempt_number=8,
            ).exists()
        )

    def test_non_dead_delivery_cannot_be_replayed(self):
        self.delivery.status = Delivery.Status.PENDING
        self.delivery.save(update_fields=["status"])

        response = self.client.post(
            f"/api/deliveries/{self.delivery.id}/replay/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_409_CONFLICT,
        )

        self.delivery.refresh_from_db()

        self.assertEqual(
            self.delivery.status,
            Delivery.Status.PENDING,
        )

    def test_replaying_nonexistent_delivery_returns_404(self):
        response = self.client.post(
            "/api/deliveries/99999/replay/"
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )



@override_settings(API_KEY="test-api-key")
class DeliveryHistoryAndStatsTests(APITestCase):

    def setUp(self):
        self.client.credentials(HTTP_X_API_KEY="test-api-key")

        self.endpoint = WebhookEndpoint.objects.create(
            name="History Test Endpoint",
            url="https://example.com/webhook",
            subscribed_events=["order.created"],
        )

        self.event = Event.objects.create(
            event_type="order.created",
            payload={"order_id": 101},
        )

        self.successful_delivery = Delivery.objects.create(
            event=self.event,
            endpoint=self.endpoint,
            status=Delivery.Status.SUCCEEDED,
            attempts=2,
            attempts_in_cycle=2,
            next_attempt_at=None,
            locked_until=None,
        )

        self.dead_delivery = Delivery.objects.create(
            event=self.event,
            endpoint=WebhookEndpoint.objects.create(
                name="Second Endpoint",
                url="https://example.com/second",
                subscribed_events=["order.created"],
            ),
            status=Delivery.Status.DEAD,
            attempts=3,
            attempts_in_cycle=3,
            next_attempt_at=None,
            locked_until=None,
            last_error="Endpoint returned HTTP 500",
        )

        self.attempt = DeliveryAttempt.objects.create(
            delivery=self.successful_delivery,
            attempt_number=2,
            status_code=200,
            response_body="Webhook received successfully",
            duration_ms=150,
        )

    # 1. Delivery list API

    def test_delivery_list_returns_all_deliveries(self):
        response = self.client.get("/api/deliveries/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

    def test_delivery_list_contains_expected_fields(self):
        response = self.client.get("/api/deliveries/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        delivery = next(
            item for item in response.data
            if item["id"] == self.successful_delivery.id
        )

        self.assertEqual(delivery["event_type"], "order.created")
        self.assertEqual(delivery["endpoint_name"], "History Test Endpoint")
        self.assertEqual(delivery["status"], Delivery.Status.SUCCEEDED)
        self.assertEqual(delivery["attempts"], 2)

    # 2. Delivery detail API

    def test_delivery_detail_returns_delivery_information(self):
        response = self.client.get(
            f"/api/deliveries/{self.successful_delivery.id}/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["event_type"], "order.created")
        self.assertEqual(response.data["endpoint_name"], "History Test Endpoint")
        self.assertEqual(response.data["status"], Delivery.Status.SUCCEEDED)

    def test_delivery_detail_includes_attempt_history(self):
        response = self.client.get(
            f"/api/deliveries/{self.successful_delivery.id}/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        history = response.data["attempts_history"]

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["attempt_number"], 2)
        self.assertEqual(history[0]["status_code"], 200)
        self.assertEqual(history[0]["response_body"], "Webhook received successfully")
        self.assertEqual(history[0]["duration_ms"], 150)

    def test_nonexistent_delivery_detail_returns_404(self):
        response = self.client.get("/api/deliveries/99999/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # 3. Delivery statistics API

    def test_delivery_stats_returns_correct_counts(self):
        response = self.client.get("/api/stats/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total"], 2)
        self.assertEqual(response.data["pending"], 0)
        self.assertEqual(response.data["processing"], 0)
        self.assertEqual(response.data["succeeded"], 1)
        self.assertEqual(response.data["dead"], 1)
        self.assertEqual(response.data["total_attempts"], 5)

    # 4. Authentication

    def test_delivery_list_rejects_request_without_api_key(self):
        self.client.credentials()

        response = self.client.get("/api/deliveries/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_delivery_detail_rejects_invalid_api_key(self):
        self.client.credentials(HTTP_X_API_KEY="wrong-key")

        response = self.client.get(
            f"/api/deliveries/{self.successful_delivery.id}/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_delivery_stats_rejects_request_without_api_key(self):
        self.client.credentials()

        response = self.client.get("/api/stats/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)



class PublicIPValidationTests(SimpleTestCase):
    
    def test_public_ip_is_allowed(self):
        from webhooks.services.security_service import is_public_ip

        self.assertTrue(is_public_ip("8.8.8.8"))

    def test_loopback_ip_is_rejected(self):
        from webhooks.services.security_service import is_public_ip

        self.assertFalse(is_public_ip("127.0.0.1"))

    def test_private_ip_is_rejected(self):
        from webhooks.services.security_service import is_public_ip

        self.assertFalse(is_public_ip("192.168.1.1"))
        self.assertFalse(is_public_ip("10.0.0.1"))

    def test_link_local_ip_is_rejected(self):
        from webhooks.services.security_service import is_public_ip

        self.assertFalse(is_public_ip("169.254.1.1"))

    def test_unspecified_ip_is_rejected(self):
        from webhooks.services.security_service import is_public_ip

        self.assertFalse(is_public_ip("0.0.0.0"))

    def test_invalid_ip_is_rejected(self):
        from webhooks.services.security_service import is_public_ip

        self.assertFalse(is_public_ip("not-an-ip"))
        
        





class PinnedTransportSecurityTests(SimpleTestCase):

    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_public_ip_resolution_is_allowed(self, mock_dns):
        from webhooks.services.pinned_transport import (
            resolve_public_addresses,
        )

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443),
            )
        ]

        result = resolve_public_addresses("example.com", 443)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][3][0], "8.8.8.8")

    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_private_ip_resolution_is_rejected(self, mock_dns):
        from webhooks.services.pinned_transport import (
            resolve_public_addresses,
        )

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("192.168.1.10", 443),
            )
        ]

        with self.assertRaises(OSError):
            resolve_public_addresses("example.com", 443)

    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_mixed_public_and_private_ips_are_rejected(self, mock_dns):
        from webhooks.services.pinned_transport import (
            resolve_public_addresses,
        )

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443),
            ),
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("127.0.0.1", 443),
            ),
        ]

        with self.assertRaises(OSError):
            resolve_public_addresses("example.com", 443)

    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_dns_failure_is_rejected(self, mock_dns):
        from webhooks.services.pinned_transport import (
            resolve_public_addresses,
        )

        mock_dns.side_effect = socket.gaierror("DNS failure")

        with self.assertRaises(OSError):
            resolve_public_addresses("example.com", 443)

    @patch("webhooks.services.pinned_transport.socket.socket")
    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_connection_uses_validated_ip_without_second_dns_lookup(
        self,
        mock_dns,
        mock_socket,
    ):
        from webhooks.services.pinned_transport import (
            PinnedHTTPConnection,
        )

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 80),
            )
        ]

        connection = PinnedHTTPConnection(
            "example.com",
            80,
            timeout=5,
        )

        connection.connect()

        mock_dns.assert_called_once_with(
            "example.com",
            80,
            type=socket.SOCK_STREAM,
        )

        mock_socket.return_value.connect.assert_called_once_with(
            ("8.8.8.8", 80)
        )

        connection.close()

    @patch("webhooks.services.pinned_transport.socket.socket")
    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_private_ip_never_reaches_socket_connect(
        self,
        mock_dns,
        mock_socket,
    ):
        from webhooks.services.pinned_transport import (
            PinnedHTTPConnection,
        )

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("127.0.0.1", 80),
            )
        ]

        connection = PinnedHTTPConnection(
            "example.com",
            80,
            timeout=5,
        )

        with self.assertRaises(OSError):
            connection.connect()

        mock_socket.assert_not_called()

    @patch("webhooks.services.pinned_transport.PinnedHTTPConnection")
    def test_connection_timeout_is_reported_as_connect_timeout(
        self,
        mock_connection_class,
    ):
        from webhooks.services.pinned_transport import (
            PinnedIPTransport,
        )

        mock_connection = mock_connection_class.return_value
        mock_connection.request.side_effect = socket.timeout(
            "Connection timed out"
        )

        request = httpx.Request(
            "POST",
            "http://example.com/",
        )

        transport = PinnedIPTransport(timeout=5)

        with self.assertRaises(httpx.ConnectTimeout):
            transport.handle_request(request)

        mock_connection.close.assert_called_once()

    
    @patch("webhooks.services.pinned_transport.PinnedHTTPConnection")
    def test_oversized_response_body_is_truncated(
        self,
        mock_connection_class,
    ):
        from webhooks.services.pinned_transport import (
            PinnedIPTransport,
        )

        mock_connection = mock_connection_class.return_value
        mock_response = mock_connection.getresponse.return_value

        mock_response.status = 200
        mock_response.read.return_value = b"x" * 10_001
        mock_response.getheaders.return_value = [
            ("Content-Type", "text/plain"),
            ("Content-Length", "10001"),
        ]

        request = httpx.Request(
            "POST",
            "http://example.com/",
        )

        transport = PinnedIPTransport(timeout=5)

        response = transport.handle_request(request)

        # Body must be capped at 10 KB.
        self.assertEqual(len(response.content), 10_000)

        # Only 10 KB plus one byte should be read.
        mock_response.read.assert_called_once_with(10_001)

        # HTTPX recalculates Content-Length for the truncated body.
        self.assertEqual(
            response.headers["content-length"],
            "10000",
        )

        mock_connection.close.assert_called_once()


    @patch("webhooks.services.pinned_transport.socket.socket")
    @patch("webhooks.services.pinned_transport.socket.getaddrinfo")
    def test_https_uses_original_hostname_for_tls_verification(
        self,
        mock_dns,
        mock_socket,
    ):
        from webhooks.services.pinned_transport import (
            PinnedHTTPSConnection,
        )

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443),
            )
        ]

        mock_tls_context = unittest.mock.Mock()
        mock_tls_socket = unittest.mock.Mock()

        mock_tls_context.wrap_socket.return_value = mock_tls_socket

        connection = PinnedHTTPSConnection(
            "example.com",
            443,
            timeout=5,
            context=mock_tls_context,
        )

        connection.connect()

        mock_socket.return_value.connect.assert_called_once_with(
            ("8.8.8.8", 443)
        )

        mock_tls_context.wrap_socket.assert_called_once_with(
            mock_socket.return_value,
            server_hostname="example.com",
        )

        self.assertIs(connection.sock, mock_tls_socket)

        connection.close()

    def test_https_context_verifies_certificates_and_hostnames(self):
        from webhooks.services.pinned_transport import (
            PinnedIPTransport,
        )

        transport = PinnedIPTransport()

        self.assertEqual(
            transport.ssl_context.verify_mode,
            ssl.CERT_REQUIRED,
        )

        self.assertTrue(
            transport.ssl_context.check_hostname
        )


class EndpointURLPortValidationTests(SimpleTestCase):

    @patch("webhooks.services.security_service.socket.getaddrinfo")
    def test_http_port_80_is_allowed(self, mock_dns):
        from webhooks.services.security_service import validate_endpoint_url

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 80),
            )
        ]

        valid, error = validate_endpoint_url("http://example.com:80")

        self.assertTrue(valid)
        self.assertIsNone(error)

    @patch("webhooks.services.security_service.socket.getaddrinfo")
    def test_https_port_443_is_allowed(self, mock_dns):
        from webhooks.services.security_service import validate_endpoint_url

        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443),
            )
        ]

        valid, error = validate_endpoint_url("https://example.com:443")

        self.assertTrue(valid)
        self.assertIsNone(error)

    def test_http_port_443_is_rejected(self):
        from webhooks.services.security_service import validate_endpoint_url

        valid, error = validate_endpoint_url("http://example.com:443")

        self.assertFalse(valid)
        self.assertIn("port 80", error)

    def test_https_port_80_is_rejected(self):
        from webhooks.services.security_service import validate_endpoint_url

        valid, error = validate_endpoint_url("https://example.com:80")

        self.assertFalse(valid)
        self.assertIn("port 443", error)
