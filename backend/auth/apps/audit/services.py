from django.conf import settings
from django.db import transaction
from apps.shared.network import client_ip

from .models import AuditLog


def audit(event, request=None, user=None, tenant=None, **metadata):
    if request is not None:
        user = user or (request.user if getattr(request, "user", None) and request.user.is_authenticated else None)
        ip = client_ip(request)
        user_agent = request.META.get("HTTP_USER_AGENT", "")[:1000]
        correlation_id = getattr(request, "correlation_id", "")
    else:
        ip = None
        user_agent = ""
        correlation_id = ""
    row = AuditLog.objects.create(
        event=event,
        user=user,
        tenant=tenant,
        ip_address=ip,
        user_agent=user_agent,
        correlation_id=correlation_id,
        metadata=metadata,
    )
    if settings.PRODUCT_PRIVACY_MODE == "product" and row.tenant_id:
        from apps.accounts.product_privacy import EVENTS, sync_events
        if row.event in EVENTS:
            # Committed local history is also the source for replay after transport failure.
            transaction.on_commit(lambda: sync_events(row.tenant_id, [row]), robust=True)
    return row
