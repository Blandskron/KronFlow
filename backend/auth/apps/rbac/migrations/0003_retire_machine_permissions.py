from django.db import migrations


def retire(apps, schema_editor):
    """Removed from every role too. The previous version puts them back with `seed_iam` when it starts."""
    Permission = apps.get_model("rbac", "Permission")
    Permission.objects.filter(code__in=["api_keys.manage", "service_accounts.manage"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("rbac", "0002_seed_vendedor_role"),
    ]

    operations = [
        migrations.RunPython(retire, migrations.RunPython.noop),
    ]
