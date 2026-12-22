"""Invoked only from the isolated admin smoke fixture with synthetic databases."""

import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4


def exercise_contact(op, internal):
    import requests
    from apps.audit.management.commands.run_iam_retention import execute_iam_retention
    from apps.contact.models import ContactMessage
    from django.core.cache import cache
    from django.core.management import call_command
    from django.test import override_settings
    from django.utils import timezone
    from rest_framework.test import APIClient

    url = "http://127.0.0.1:18093"
    key = secrets.token_urlsafe()
    path = "/api/v1/contact/messages/"
    dsar = path + "dsar/?email=pilot@example.com"
    form = dict(
        name="Example", email="Pilot@example.com", message="Demo", accept_terms=True
    )
    old = ContactMessage.objects.create(**form)
    ContactMessage.objects.filter(pk=old.pk).update(
        created_at=timezone.now() - timedelta(days=181)
    )
    keep = ContactMessage.objects.create(**dict(form, email="keep@example.com"))
    client = APIClient(enforce_csrf_checks=True)

    @contextmanager
    def mode(value):
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--port",
                "18093",
                "--no-access-log",
            ],
            cwd=op,
            env=dict(
                PATH=os.environ["PATH"],
                HOME="/tmp",
                CONTACT_MODE=value,
                CONTACT_INTERNAL_TOKEN=key,
                INTERNAL_TOKEN=internal,
                DATABASE_URL="postgresql+psycopg://pilot@127.0.0.1:55433/runtime",
            ),
        )
        try:
            for _ in range(150):
                try:
                    if requests.get(url + "/readyz", timeout=1).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Contact API did not start")
            with override_settings(
                CONTACT_MODE=value,
                CONTACT_INTERNAL_TOKEN=key,
                OPERATIONAL_SERVICE_URL=url,
            ):
                yield
        finally:
            process.terminate()
            process.wait()

    cache.clear()
    token = client.get("/api/v1/contact/csrf/").data["data"]["csrfToken"]

    def post(payload):
        return client.post(path, payload, format="json", HTTP_X_CSRFTOKEN=token)

    with mode("paused"):
        assert post(form).status_code == 503
        call_command("contact_cutover", "product")
        assert not ContactMessage.objects.exists()
    with mode("product"):
        assert (
            requests.post(
                url + "/internal/landing/export",
                json={},
                headers={"X-Internal-Token": internal},
            ).status_code
            == 403
        )
        cache.clear()
        assert (
            client.post(
                path, form, format="json", HTTP_X_CSRFTOKEN="invalid"
            ).status_code
            == 403
        )
        payload = dict(form, submission_id=str(uuid4()))
        first = post(payload)
        assert first.status_code == 201, first.status_code
        assert post(payload).data["data"] == first.data["data"]
        assert post(dict(payload, name="Other")).status_code == 400
        assert post(dict(form, accept_terms=False)).status_code == 400
        assert post(dict(form, message="x" * 2001)).status_code == 400
        assert post(form).status_code == 429
        assert not ContactMessage.objects.exists()
        assert client.get(dsar).status_code in (401, 403)
        from django.contrib.auth import get_user_model

        staff = get_user_model().objects.get(username="owner")
        client.force_authenticate(user=staff)
        assert client.delete(dsar).status_code == 403
        staff.is_staff = True
        result = client.get(dsar)
        assert result.status_code == 200 and result.data["data"]["count"] == 2
        assert all(
            "ip_address" not in r and "user_agent" not in r
            for r in result.data["data"]["items"]
        )
        assert execute_iam_retention()["deleted_contacts"] == 1
        assert client.delete(dsar).data["data"]["deleted"] == 1
        assert client.get(dsar).data["data"]["count"] == 0
    with mode("paused"):
        call_command("contact_cutover", "auth")
        assert ContactMessage.objects.get().id == keep.id
    print(
        "OK: contact parity, CSRF, throttle, idempotency, DSAR, retention and rollback"
    )
