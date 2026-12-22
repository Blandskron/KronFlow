from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from apps.accounts.product_privacy import reconcile, Unavailable


class Command(BaseCommand):
    help = "Transfer product preferences under a maintenance freeze, replaying erasures first."

    def add_arguments(self, parser):
        parser.add_argument("direction", choices=["product", "auth"])

    def handle(self, *args, **options):
        if settings.PRODUCT_PRIVACY_MODE != "paused":
            raise CommandError("Freeze writers before changing profile ownership")
        try:
            with transaction.atomic():
                total = reconcile(rollback=options["direction"] == "auth")
        except (Unavailable, OSError, ValueError):
            raise CommandError(
                "Parity or erasure check failed. Keep writers frozen."
            ) from None
        self.stdout.write(f"profiles verified={total}")
