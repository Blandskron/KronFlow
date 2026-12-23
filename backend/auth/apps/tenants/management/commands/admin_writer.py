from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.tenants import admin_facade as facade
from apps.tenants import admin_fence


class Command(BaseCommand):
    help = "Compare or switch the writer of tenants, memberships and roles, with requests on hold."

    def add_arguments(self, parser):
        parser.add_argument(
            "action",
            choices=[
                "arm",
                "disarm",
                "status",
                "freeze",
                "sync",
                "activate",
                "rollback",
                "cancel",
            ],
        )

    @transaction.atomic
    def handle(self, action, **options):
        try:
            facade.lock(exclusive=True)
            state = facade.remote("compare")
            if state["pending"]:
                facade.resolve(state["pending"])
                state = facade.remote("compare")
            doc = facade.snapshot()
            if action in {"arm", "disarm"}:
                if connection.vendor != "postgresql" or state["mode"] != "auth":
                    raise CommandError(
                        "Fence changes require PostgreSQL with Auth as writer."
                    )
                if action == "arm":
                    admin_fence.install()
                else:
                    admin_fence.uninstall()
                return f"armed={admin_fence.armed()}"
            if action in {"freeze", "activate"} and (
                connection.vendor != "postgresql" or not admin_fence.armed()
            ):
                raise CommandError("Arm the PostgreSQL fence before switching writers.")
            if action in {"activate", "rollback"} and not facade.matches(state, doc):
                raise CommandError("Projection mismatch. Keep writes frozen.")
            if action != "status":
                state = facade.remote(
                    action,
                    revision=state["revision"],
                    expected=facade.checksum(doc),
                    snapshot=doc if action == "sync" else None,
                )
            return f"mode={state['mode']} revision={state['revision']} parity={facade.matches(state, doc)}"
        except facade.Unavailable:
            raise CommandError(
                "Administrative pilot unavailable or transition denied."
            ) from None
