
import time

from django.core.management.base import BaseCommand

from webhooks.services.worker_service import process_one_delivery


class Command(BaseCommand):
    help = "Run the webhook delivery worker."

    def add_arguments(self, parser):
        parser.add_argument(
            "--poll-interval",
            type=float,
            default=1.0,
            help="Seconds to wait when no delivery is available.",
        )

    def handle(self, *args, **options):
        poll_interval = options["poll_interval"]

        self.stdout.write(
            self.style.SUCCESS("Webhook worker started.")
        )

        try:
            while True:
                processed = process_one_delivery()

                if not processed:
                    time.sleep(poll_interval)

        except KeyboardInterrupt:
            self.stdout.write(
                self.style.WARNING("Webhook worker stopped.")
            )
