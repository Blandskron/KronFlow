"""Move a frozen, small installation through the private contact API."""

from datetime import UTC, datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import connection, transaction

from apps.contact.models import ContactMessage
from apps.contact.product import remote, Unavailable


def canonical(rows):
    for row in rows:
        value = row["created_at"]
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        row["created_at"] = value.astimezone(UTC).isoformat()
    return rows


def local():
    rows = list(ContactMessage.objects.order_by("id").values()[:501])
    if len(rows) > 500:
        raise CommandError("Batch limit exceeded")
    return canonical(rows)


def verify(left, right):
    if left != right:
        raise CommandError("Contact parity mismatch. Keep both sides frozen.")


class Command(BaseCommand):
    help = "Move up to 500 frozen landing enquiries without replaying notifications."

    def add_arguments(self, parser):
        parser.add_argument("direction", choices=["product", "auth"])

    def handle(self, *args, **options):
        if settings.CONTACT_MODE != "paused" or connection.vendor != "postgresql":
            raise CommandError("Frozen PostgreSQL required")
        try:
            self.move(options["direction"])
        except Unavailable:
            raise CommandError(
                "Contact service unavailable. Stay paused and retry the same direction."
            ) from None

    def move(self, direction):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "LOCK TABLE iam_contact_message IN ACCESS EXCLUSIVE MODE"
                )
            source = local()
            if direction == "product":
                remote("load", rows=source)
                verify(source, canonical(remote("snapshot")["rows"]))
                ContactMessage.objects.all().delete()
            else:
                source = canonical(remote("snapshot")["rows"])
                if not local():
                    for row in source:
                        ContactMessage.objects.create(**row)
                        ContactMessage.objects.filter(pk=row["id"]).update(
                            created_at=row["created_at"]
                        )
                    with connection.cursor() as cursor:
                        for sql in connection.ops.sequence_reset_sql(
                            no_style(), [ContactMessage]
                        ):
                            cursor.execute(sql)
                verify(source, local())
        # Commit the restored copy before clearing the product. The API compares again.
        if direction == "auth":
            remote("clear", rows=source)
        self.stdout.write(f"direction={direction} verified={len(source)}")
