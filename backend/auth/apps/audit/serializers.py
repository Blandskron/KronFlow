from rest_framework import serializers

from apps.accounts import product_privacy as privacy
from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        if instance.tenant_id and instance.event in privacy.EVENTS and privacy.enabled():
            rows = privacy.sync_events(instance.tenant_id, [instance])
            if len(rows) != 1 or rows[0]["id"] != instance.pk:
                raise privacy.Unavailable
            return rows[0]
        return super().to_representation(instance)

    class Meta:
        model = AuditLog
        fields = ["id", "event", "tenant", "user", "ip_address", "metadata", "created_at"]
