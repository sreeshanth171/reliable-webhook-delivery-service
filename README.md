# Reliable Webhook Delivery Service

A reliable webhook delivery system built with Django REST Framework, PostgreSQL, and Python.

## Overview

The **Reliable Webhook Delivery Service** is a backend system that enables applications to publish events and reliably deliver them to external services through webhooks.

Webhook delivery can fail because of network errors, unavailable endpoints, or temporary server issues. This project addresses these problems using background processing, automatic retries, delivery tracking, and failure recovery.

The system is designed to make webhook delivery more reliable, secure, and manageable.

## Key Features

- **Endpoint Management:** Register, retrieve, and deactivate webhook endpoints.
- **Event Publishing:** Publish events and automatically create delivery jobs for matching active endpoints.
- **Background Processing:** A separate worker processes pending webhook deliveries.
- **Automatic Retries:** Retry failed deliveries using exponential backoff with jitter.
- **HMAC Signatures:** Sign outgoing webhook requests so receiving applications can verify authenticity.
- **Idempotency:** Prevent duplicate event creation when an idempotency key is reused.
- **Dead-Letter Queue:** Store deliveries that exhaust their retry attempts for inspection and replay.
- **Delivery History:** Track individual attempts, HTTP status codes, response bodies, and errors.
- **Lease Recovery:** Recover jobs left unfinished when a worker stops unexpectedly.
- **SSRF Protection:** Validate endpoint URLs to prevent requests to restricted network addresses.
- **API-Key Authentication:** Protect API endpoints using an API key.
- **Statistics and Health Checks:** Monitor delivery statistics and service health.

## System Architecture

The service has three main components:

1. **Django REST API:** Accepts requests to register endpoints, publish events, and manage deliveries.
2. **PostgreSQL:** Stores endpoints, events, delivery jobs, and attempt history.
3. **Background Worker:** Claims pending jobs, sends HTTP requests, and handles retries.

### Architecture Diagram

```mermaid
flowchart TD
    A[Client Application] -->|API Request| B[Django REST API]
    B -->|Store Events and Jobs| C[(PostgreSQL)]
    C -->|Fetch Pending Jobs| D[Background Worker]
    D -->|HTTP POST + HMAC| E[External Webhook Endpoint]
    E -->|HTTP Response| D
    D -->|Update Status and Attempts| C
    B -->|Retrieve Delivery Status| C
    B -->|API Response| A
```

The API and worker operate as separate processes and communicate through PostgreSQL. This keeps event publishing independent of actual webhook delivery.

## How It Works

1. **Register an Endpoint:** A client registers a destination URL and specifies the event types it wants to receive.
2. **Publish an Event:** The client sends an event containing an event type and payload. It can optionally provide an idempotency key to prevent duplicate event creation.
3. **Match Subscriptions:** The service identifies active endpoints subscribed to that event type.
4. **Create Delivery Jobs:** A delivery job is created for each matching endpoint and stored in PostgreSQL.
5. **Claim a Job:** The worker safely claims an available job using PostgreSQL row-level locking.
6. **Send the Webhook:** The worker sends an HTTP POST request containing the event data and an HMAC signature.
7. **Process the Response:**
   - Successful deliveries are marked as succeeded.
   - Failed deliveries are scheduled for another attempt when retries remain.
   - Deliveries that exhaust their retry attempts are moved to the dead-letter queue.
8. **Record Delivery History:** Every attempt is recorded with its status code, response body, duration, and error information.

### Event Delivery Flow

```mermaid
flowchart TD
    A[Client publishes event] --> B[Validate request]
    B --> C{Duplicate idempotency key?}
    C -->|Yes| D[Return existing event result]
    C -->|No| E[Find matching active endpoints]
    E --> F[Create delivery jobs]
    F --> G[Worker claims pending job]
    G --> H[Send signed HTTP POST]
    H --> I{Successful response?}
    I -->|Yes| J[Mark delivery succeeded]
    I -->|No| K{Retries remaining?}
    K -->|Yes| L[Schedule retry with backoff]
    L --> G
    K -->|No| M[Move to dead-letter queue]
    J --> N[Record attempt history]
    M --> N
```

Database transactions are used to persist events and their corresponding delivery jobs together.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.14 | Backend programming language |
| Django 6.1 | Backend web framework |
| Django REST Framework | REST API development |
| PostgreSQL 18 | Persistent database |
| HTTPX | Sending HTTP webhook requests |
| Docker | Application containerization |
| Docker Compose | Managing application services |
| Gunicorn | WSGI application server |
| Django Test Framework | Automated testing |
| Locust | Performance and load testing |
| GitHub Actions | Continuous integration |

## Project Structure

```text
reliable-webhook-delivery-service/
│
├── config/
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   ├── asgi.py
│   └── __init__.py
│
├── webhooks/
│   ├── management/
│   │   └── commands/
│   │       └── run_worker.py
│   ├── migrations/
│   ├── services/
│   │   ├── delivery_service.py
│   │   ├── pinned_transport.py
│   │   ├── retry_service.py
│   │   ├── security_service.py
│   │   ├── signature_service.py
│   │   └── worker_service.py
│   ├── admin.py
│   ├── apps.py
│   ├── models.py
│   ├── permissions.py
│   ├── serializers.py
│   ├── tests.py
│   ├── urls.py
│   └── views.py
│
├── receiver/
│   └── server.py
│
├── .github/
│   └── workflows/
│       └── tests.yml
│
├── .dockerignore
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── locustfile.py
├── manage.py
├── requirements.txt
└── README.md
```

## Getting Started

### Prerequisites

Make sure you have installed:

- Python 3.14+
- Docker Desktop
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/sreeshanth171/reliable-webhook-delivery-service.git

cd reliable-webhook-delivery-service
```

### 2. Configure Environment Variables

Create a `.env` file in the project root.

Add the following configuration:

```env
APP_NAME=Reliable Webhook Delivery Service

DJANGO_SECRET_KEY=replace-with-a-secure-secret-key
DEBUG=False
ALLOWED_HOSTS=localhost,127.0.0.1,host.docker.internal

API_KEY=replace-with-a-secure-api-key

DB_NAME=webhook_db
DB_USER=postgres
DB_PASSWORD=replace-with-a-secure-database-password
DB_HOST=db
DB_PORT=5432
```

Generate unique secret values for your environment. Never commit your actual `.env` file or secrets to GitHub.

### 3. Build and Start the Services

```bash
docker compose up --build -d
```

Docker Compose starts:

- PostgreSQL database
- Django REST API running with Gunicorn
- Background webhook worker

Database migrations run automatically when the API container starts.

### 4. Verify the Application

Check the running containers:

```bash
docker compose ps
```

Check the API health endpoint:

```bash
curl http://localhost:8000/api/health/
```

View application logs:

```bash
docker compose logs api
docker compose logs worker
```

### 5. Stop the Services

Stop the application:

```bash
docker compose down
```

To stop the application and remove its database volume:

```bash
docker compose down -v
```

**Warning:** The second command permanently deletes the PostgreSQL data stored in the Compose volume.

## API Documentation

All API endpoints except the health check require the following header:

```http
X-API-Key: your-api-key
```

### Available Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/health/` | Check service health |
| GET | `/api/endpoints/` | List webhook endpoints |
| POST | `/api/endpoints/` | Register a webhook endpoint |
| GET | `/api/endpoints/{id}/` | Retrieve endpoint details |
| PATCH | `/api/endpoints/{id}/deactivate/` | Update endpoint active status |
| POST | `/api/events/` | Publish an event |
| GET | `/api/deliveries/` | List delivery records |
| GET | `/api/deliveries/{id}/` | Retrieve delivery details |
| POST | `/api/deliveries/{id}/replay/` | Replay a dead delivery |
| GET | `/api/stats/` | Retrieve delivery statistics |

### Publish an Event

**Request:**

```http
POST /api/events/
X-API-Key: your-api-key
Content-Type: application/json
Idempotency-Key: unique-request-id
```

The `Idempotency-Key` header is optional.

**Example request body:**

```json
{
  "event_type": "order.created",
  "payload": {
    "order_id": 123,
    "amount": 2500,
    "currency": "INR"
  }
}
```

The service validates the request, checks idempotency when a key is supplied, identifies matching endpoints, and creates delivery jobs.

### Authentication

API authentication is performed using the `X-API-Key` request header.

The health endpoint is publicly accessible, while the other API endpoints require a valid API key.

## Reliability Mechanisms

### 1. Automatic Retries

Failed webhook deliveries are scheduled for another attempt instead of being immediately abandoned.

The service uses exponential backoff with jitter to space out retry attempts and reduce repeated requests during temporary failures.

### 2. HMAC Signature Verification

Outgoing webhook requests include an HMAC signature generated using the endpoint's secret.

The receiving application can verify the signature to confirm that the request was generated using the shared secret and that the payload has not been modified.

### 3. Idempotency

The API optionally accepts an `Idempotency-Key` header when publishing events.

Reusing the same key prevents duplicate event creation and helps clients safely retry publishing requests.

### 4. Dead-Letter Queue

Deliveries that exhaust their retry attempts are moved into a dead-letter state.

They can be inspected and manually replayed through the API.

### 5. Concurrent Job Processing

The worker uses PostgreSQL row-level locking with `SELECT FOR UPDATE SKIP LOCKED` to claim jobs safely.

This prevents multiple workers from claiming the same available job simultaneously.

### 6. Lease Recovery

A worker that claims a job receives a time-limited lease.

If a worker stops unexpectedly and the lease expires, the job can become available for recovery.

### 7. SSRF Protection

Webhook endpoint URLs are validated to reject private, loopback, and otherwise restricted IP addresses, as well as unsupported schemes and ports.

## Testing

The project includes automated tests covering API functionality, delivery processing, and reliability mechanisms.

Run the test suite:

```bash
python manage.py test
```

### Test Results

- **69 automated tests passed** in the local test suite.
- GitHub Actions CI pipeline completed successfully.
- PostgreSQL integration was tested through Docker Compose.
- End-to-end webhook delivery was verified using a real HTTP receiver.
- HMAC signature verification was successfully tested.
- Retry handling and delivery attempt history were verified.

## Load Testing

Performance testing was conducted using Locust.

### Test Configuration and Results

| Parameter | Result |
|---|---:|
| Concurrent users | 10 |
| Test duration | 60 seconds |
| Total requests | 762 |
| Requests per second | 5.4 |
| Average response time | 25.66 ms |
| 95th percentile response time | 45 ms |
| 99th percentile response time | 78 ms |
| Failed requests | 0 |

### Endpoint Performance

| Endpoint | Requests | Average Response Time |
|---|---:|---:|
| `/api/events/` | 392 | 32.29 ms |
| `/api/health/` | 226 | 16.98 ms |
| `/api/stats/` | 144 | 21.23 ms |

The load test completed with zero failed requests under the tested workload.

These results represent a small-scale test with 10 concurrent users and should not be interpreted as the maximum capacity of the system.

## Future Improvements

Potential improvements for future versions include:

- **Dashboard:** Build a web dashboard to monitor webhook endpoints, events, and delivery attempts.
- **Multiple Workers:** Scale delivery processing by running multiple worker instances.
- **Improved Monitoring:** Add structured logging, metrics, and alerting.
- **Advanced Security:** Introduce stronger outbound network controls and DNS resolution protections.
- **Deployment:** Deploy the service to a cloud environment with HTTPS and production-specific settings.
- **Performance Optimization:** Conduct larger load tests and optimize database queries and worker throughput.
- **API Documentation:** Add interactive API documentation using OpenAPI and Swagger.
