from django.db import migrations
from django.utils import timezone


def deactivate(apps, schema_editor):
    """The rows stay as history. To go back, each one is reactivated by hand with a new secret."""
    apps.get_model("security", "ServiceAccount").objects.filter(status="active").update(status="disabled")
    now = timezone.now()
    apps.get_model("security", "APIKey").objects.filter(status="active").update(status="revoked", revoked_at=now)


class Migration(migrations.Migration):

    dependencies = [
        ("security", "0003_password_reset_attempts"),
    ]

    operations = [
        migrations.RunPython(deactivate, migrations.RunPython.noop),
    ]
