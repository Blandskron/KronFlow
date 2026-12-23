"""Private product client. Subjects always come from authenticated Django objects."""

import base64
import hashlib
import re
from urllib.parse import urlsplit
from uuid import uuid4
from datetime import datetime, timedelta
from django.utils import timezone

import requests
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from rest_framework.exceptions import APIException

from apps.audit.models import AuditLog
from apps.shared.middleware import trace_headers

FIELDS = ("display_name", "phone", "timezone", "locale")
EVENTS = (
    "tenant_created",
    "tenant_owner_assigned",
    "invitation_sent",
    "invitation_accepted",
    "invitation_expired",
    "invitation_revoked",
    "role_changed",
    "member_role_changed",
    "member_removed",
    "member_changed",
)
DETAILS = ("action", "role_id", "membership_id", "invitation_id", "revoked")


class Unavailable(APIException):
    status_code = 503
    default_detail = "Perfil de producto no disponible."


def enabled():
    if settings.PRODUCT_PRIVACY_MODE not in {"auth", "product"}:
        raise Unavailable
    return settings.PRODUCT_PRIVACY_MODE == "product"


def remote(action, **payload):
    token = settings.PRODUCT_PRIVACY_TOKEN
    if (
        not token
        or not settings.OPERATIONAL_INTERNAL_TOKEN
        or token == settings.OPERATIONAL_INTERNAL_TOKEN
    ):
        raise Unavailable
    try:
        response = requests.post(
            f"{settings.OPERATIONAL_SERVICE_URL.rstrip('/')}/internal/product-privacy/{action}",
            headers={
                **trace_headers(),
                "X-Internal-Token": settings.OPERATIONAL_INTERNAL_TOKEN,
                "X-Privacy-Token": token,
            },
            json=payload,
            allow_redirects=False,
            timeout=15,
        )
        if response.status_code == 200:
            body = response.json()
            if body.get("success") is True and isinstance(body.get("data"), dict):
                return body["data"]
    except (requests.RequestException, ValueError, AttributeError):
        pass
    raise Unavailable


def path_for(profile):
    if not profile.avatar_url:
        return None
    path = urlsplit(profile.avatar_url).path
    prefix = urlsplit(settings.MEDIA_URL).path
    if not path.startswith(prefix) or not re.fullmatch(
        rf"profiles/{profile.user_id}/[a-f0-9]{{32}}\.webp", path[len(prefix) :]
    ):
        raise Unavailable
    return path[len(prefix) :]


def legacy_bytes(profile):
    path = path_for(profile)
    if not path:
        return b""
    with default_storage.open(path, "rb") as file:
        raw = file.read(3 * 1024 * 1024 + 1)
    if not raw or len(raw) > 3 * 1024 * 1024:
        raise Unavailable
    return raw


def verified(uid, item):
    raw = base64.b64decode(item["avatar"], validate=True)
    if (
        item["user_id"] != uid
        or hashlib.sha256(raw).hexdigest() != item["avatar_digest"]
    ):
        raise Unavailable
    return raw


def write(uid, revision, fields, avatar=None):
    args = {}
    if avatar is not None:
        args = dict(
            avatar=base64.b64encode(avatar).decode(),
            avatar_digest=hashlib.sha256(avatar).hexdigest(),
        )
    item = remote("write", user_id=uid, revision=revision, fields=fields, **args)[
        "profile"
    ]
    raw = verified(uid, item)
    if (avatar is not None and raw != avatar) or any(
        item[k] != v for k, v in fields.items()
    ):
        raise Unavailable
    return item


def read(profile):
    uid = profile.user_id
    item = remote("read", user_id=uid)["profile"]
    if item is None:
        return write(
            uid, 0, {k: getattr(profile, k) for k in FIELDS}, legacy_bytes(profile)
        )
    verified(uid, item)
    return item


def present(profile, data):
    if enabled():
        item = read(profile)
        data.update({k: item[k] for k in FIELDS})
        data["avatar_url"] = (
            "data:image/webp;base64," + item["avatar"] if item["avatar"] else ""
        )
    return data


def sync_events(tenant_id, events):
    batch = [
        dict(
            id=e.pk,
            user_id=e.user_id,
            tenant_id=e.tenant_id,
            event=e.event,
            created_at=e.created_at.isoformat(),
            details={k: v for k, v in e.metadata.items() if k in DETAILS},
        )
        for e in events
    ]
    result = remote("audit", tenant_id=tenant_id, events=batch)["events"]
    if any(e["tenant"] != tenant_id for e in result):
        raise Unavailable
    return result


def scrub(profile):
    path = path_for(profile)
    if path:
        transaction.on_commit(lambda: default_storage.delete(path))
    profile.display_name = "Anonimizado"
    profile.phone = profile.avatar_url = ""
    profile.locale = "es-CL"
    profile.timezone = "America/Santiago"
    profile.save(update_fields=[*FIELDS, "avatar_url", "updated_at"])
    AuditLog.objects.filter(user_id=profile.user_id, event__in=EVENTS).update(
        user=None, ip_address=None, user_agent="", metadata={}, correlation_id=""
    )


def reconcile(rollback=False):
    from .models import UserProfile

    erased = set(remote("erasures")["users"])
    count = 0
    for profile in (
        UserProfile.objects.select_related("user").order_by("user_id").iterator()
    ):
        uid = profile.user_id
        if uid in erased and profile.user.is_active:
            raise Unavailable  # Identity recovery must replay its own revocation first.
        if uid in erased or (
            not profile.user.is_active
            and profile.user.email == f"anon-{uid}@erased.invalid"
        ):
            remote("erase", user_id=uid)
            scrub(profile)
            continue
        item = remote("read", user_id=uid)["profile"] if rollback else read(profile)
        if not item:
            raise Unavailable
        raw = verified(uid, item)
        if rollback:
            if raw != legacy_bytes(profile):
                previous = path_for(profile)
                profile.avatar_url = ""
                if raw:
                    path = default_storage.save(
                        f"profiles/{uid}/{uuid4().hex}.webp", ContentFile(raw)
                    )
                    profile.avatar_url = settings.PRODUCT_MEDIA_ORIGIN.rstrip(
                        "/"
                    ) + default_storage.url(path)
                    if legacy_bytes(profile) != raw:
                        raise Unavailable
                if previous:
                    transaction.on_commit(
                        lambda path=previous: default_storage.delete(path)
                    )
            for field in FIELDS:
                setattr(profile, field, item[field])
            profile.save(update_fields=[*FIELDS, "avatar_url", "updated_at"])
        elif raw != legacy_bytes(profile) or any(
            item[k] != getattr(profile, k) for k in FIELDS
        ):
            raise Unavailable
        count += 1
    events = AuditLog.objects.filter(event__in=EVENTS, tenant_id__isnull=False)
    for tenant_id in events.order_by().values_list("tenant_id", flat=True).distinct():
        batch = []
        for event in events.filter(tenant_id=tenant_id).order_by("pk").iterator():
            batch.append(event)
            if len(batch) == 100:
                sync_events(tenant_id, batch)
                batch = []
        if batch:
            sync_events(tenant_id, batch)
    expired(AuditLog.objects.all()).delete()
    remote("retain")
    return count


def expired(logs):
    return logs.filter(
        tenant_id__isnull=False,
        event__in=EVENTS,
        created_at__lt=timezone.now() - timedelta(days=365),
    )


def retained(logs):
    return logs.exclude(pk__in=expired(logs).values("pk"))


def export_events(uid, history):
    from collections import defaultdict

    groups = defaultdict(list)
    for event in history.filter(tenant_id__isnull=False, event__in=EVENTS).order_by(
        "-created_at"
    )[:200]:
        groups[event.tenant_id].append(event)
    for tenant, events in groups.items():
        sync_events(tenant, events)
    rows = remote("export", user_id=uid)["events"]
    local = list(
        history.exclude(tenant_id__isnull=False, event__in=EVENTS)
        .order_by("-created_at")[:200]
        .values("id", "event", "tenant_id", "created_at")
    )
    for row in rows:
        row["created_at"] = datetime.fromisoformat(row["created_at"])
    return sorted(local + rows, key=lambda row: row["created_at"], reverse=True)[:200]
