from django.core.management.base import BaseCommand

from apps.rbac.services import seed_permissions
from apps.security.services import get_active_signing_key


class Command(BaseCommand):
    help = "Inicializa los permisos base y la primera clave de firma."

    def handle(self, *args, **options):
        seed_permissions()
        key = get_active_signing_key()
        self.stdout.write(self.style.SUCCESS(f"IAM avanzado inicializado con signing key {key.kid}."))
