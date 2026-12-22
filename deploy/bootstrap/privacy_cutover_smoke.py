"""Only invoked by admin_cutover_smoke inside its disposable networkless fixture."""

import base64
import hashlib
from datetime import timedelta
from uuid import uuid4


def exercise_privacy(work, token):
    import pyvips
    from django.contrib.auth import get_user_model
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.core.management import call_command
    from django.test import override_settings
    from django.utils import timezone
    from rest_framework.test import APIClient
    from apps.accounts import product_privacy as privacy
    from apps.audit.models import AuditLog
    from apps.tenants.models import Tenant

    users = get_user_model().objects
    owner = users.get(username="owner")
    member = users.get(username="other")
    tenant, other = Tenant.objects.order_by("pk")[:2]
    root = "/api/v1/auth/"
    client = APIClient()
    raw = pyvips.Image.black(24, 16, bands=3).webpsave_buffer(strip=True)
    with override_settings(
        ADMIN_PILOT_URL="",
        MEDIA_ROOT=work / "media",
        PRODUCT_PRIVACY_TOKEN=token,
        PRODUCT_PRIVACY_MODE="paused",
    ):
        path = default_storage.save(
            f"profiles/{member.pk}/{uuid4().hex}.webp", ContentFile(raw)
        )
        member.profile.avatar_url = "http://localhost" + default_storage.url(path)
        member.profile.save()
        event = AuditLog.objects.create(
            user=member,
            tenant=tenant,
            event="member_changed",
            metadata={"action": "updated", "email": "private@example.com"},
        )
        old = AuditLog.objects.create(user=owner, tenant=tenant, event="member_changed")
        AuditLog.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=366)
        )
        call_command("privacy_cutover", "product")
        assert not AuditLog.objects.filter(pk=old.pk).exists()
        prior = privacy.read(member.profile)
        assert privacy.verified(member.pk, prior) == raw
        client.force_authenticate(user=member, token={"tenant_id": tenant.pk})
        assert client.get(root + "me/export/").status_code == 503
        with override_settings(PRODUCT_PRIVACY_MODE="product"):
            assert APIClient().get(root + "me/export/").status_code == 401
            assert (
                client.patch(
                    root + "profile/",
                    {"locale": "en-US", "timezone": "UTC"},
                    format="json",
                ).status_code
                == 200
            )
            uploaded = SimpleUploadedFile(
                "demo.png",
                pyvips.Image.black(40, 40).pngsave_buffer(),
                content_type="image/png",
            )
            assert (
                client.post(
                    root + "profile/avatar/", {"image": uploaded}, format="multipart"
                ).status_code
                == 200
            )
            data = client.get(root + "me/export/").json()["data"]
            assert data["user"]["profile"]["locale"] == "en-US"
            avatar = base64.b64decode(
                data["user"]["profile"]["avatar_url"].split(",")[1]
            )
            assert (
                hashlib.sha256(avatar).hexdigest()
                == privacy.read(member.profile)["avatar_digest"]
            )
            assert any(row["id"] == event.pk for row in data["audit_events"])
            client.force_authenticate(user=owner, token={"tenant_id": tenant.pk})
            assert (
                client.get("/api/v1/audit/", HTTP_X_TENANT_ID=str(other.pk)).status_code
                == 403
            )
            entry = client.get(f"/api/v1/audit/{event.pk}/")
            assert entry.status_code == 200, entry.status_code
            assert "no-store" in entry["Cache-Control"]
            team = client.get(f"/api/v1/tenants/{tenant.pk}/members/")
            assert team.status_code == 200
            assert any(
                row["avatar_url"].startswith("data:image/webp;base64,")
                for row in team.json()["data"]
            )
            assert entry.json()["data"]["metadata"] == {"action": "updated"}
            owner_profile = privacy.read(owner.profile)
            privacy.write(owner.pk, owner_profile["revision"], {}, raw)
            assert "private@example.com" not in str(entry.json())
            assert (
                client.post(
                    root + "me/erase/", {"confirmed": True}, format="json"
                ).status_code
                == 409
            )
            assert (
                client.patch(
                    root + "profile/", {"locale": "es-PE"}, format="json"
                ).status_code
                == 200
            )
            client.force_authenticate(user=member, token={"tenant_id": tenant.pk})
            erased = client.post(root + "me/erase/", {"confirmed": True}, format="json")
            assert erased.status_code == 200, erased.status_code
            assert not default_storage.exists(path)
        member.profile.refresh_from_db()
        member.profile.phone = "restored"
        member.profile.save()
        for _ in range(2):
            call_command("privacy_cutover", "auth")
        owner.profile.refresh_from_db()
        member.profile.refresh_from_db()
        assert privacy.legacy_bytes(owner.profile) == raw
        assert owner.profile.locale == "es-PE" and member.profile.phone == ""
        assert member.pk in privacy.remote("erasures")["users"]
        event.refresh_from_db()
        assert event.user_id is None and event.metadata == {}
        try:
            privacy.write(member.pk, 0, {k: prior[k] for k in privacy.FIELDS}, raw)
        except privacy.Unavailable:
            pass
        else:
            raise AssertionError("Stale backup accepted")
        print(
            "OK: privacy transfer, WebP digest, tenant audit, owner guard, retention and double erasure replay"
        )
