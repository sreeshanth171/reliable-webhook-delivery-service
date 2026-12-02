
import os
import sys
from pathlib import Path

# Add the project root to Python's import path.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Initialise Django before importing Django-dependent modules.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()

from http.server import BaseHTTPRequestHandler, HTTPServer
from webhooks.services.signature_service import verify_signature



WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET")

if not WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET environment variable is required.")


class WebhookReceiver(BaseHTTPRequestHandler):

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        payload = self.rfile.read(content_length)

        timestamp = self.headers.get("X-Webhook-Timestamp", "")
        signature = self.headers.get("X-Webhook-Signature", "")

        is_valid = verify_signature(
            payload=payload,
            secret=WEBHOOK_SECRET,
            timestamp=timestamp,
            signature=signature,
        )

        if not is_valid:
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"Invalid webhook signature")
            print("Rejected webhook: invalid signature")
            return

        print("\nWebhook received successfully!")
        print("Delivery ID:", self.headers.get("X-Webhook-Delivery"))
        print("Attempt:", self.headers.get("X-Webhook-Attempt"))
        print("Payload:", payload.decode("utf-8"))

        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Webhook received successfully")

    def log_message(self, format, *args):
        print("Receiver:", format % args)


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", 9000), WebhookReceiver)

    print("Local webhook receiver running at http://127.0.0.1:9000")
    print("Press CTRL+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nReceiver stopped.")
        server.server_close()
