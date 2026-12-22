"""Phase 0. Run only in a clean git archive, with backend/auth requirements."""

import hashlib
import json
import os
import re
import runpy
import sqlite3
import sys
import time
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet


def digest(data):
    return hashlib.sha256(data).hexdigest()


def exercise(auth):
    from apps.accounts.models import UserProfile
    from apps.accounts.tokens import issue_tokens
    from apps.rbac.services import BASE_ROLES, seed_roles_for_tenant
    from apps.tenants.models import Tenant, TenantMembership
    from django.apps import apps
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection
    from django.urls import resolve
    from drf_spectacular.generators import SchemaGenerator
    from rest_framework.schemas.generators import EndpointEnumerator
    from rest_framework.test import APIClient, APIRequestFactory

    assert (
        connection.vendor == "sqlite" and connection.settings_dict["NAME"] == ":memory:"
    )
    call_command("migrate", verbosity=0, interactive=False)
    user = get_user_model().objects.create_user(username="lab", password=None)
    get_user_model().objects.create_user(username="inactive", is_active=False)
    for name in ("alpha", "beta"):
        tenant = Tenant.objects.create(
            name=name, legal_name=name, slug=name, created_by=user
        )
        seed_roles_for_tenant(tenant)
        membership = TenantMembership.objects.create(tenant=tenant, user=user)
    refresh, _ = issue_tokens(user, membership, APIRequestFactory().post("/"))

    schema = SchemaGenerator().get_schema(public=True)
    routes = {}
    factory = APIRequestFactory(HTTP_HOST="localhost")
    for path, method, callback in EndpointEnumerator().get_api_endpoints():
        if not path.startswith("/api/v1/"):
            continue
        group = path.split("/")[3]
        owner, client = {
            "contact": ("product", "landing"),
            "tenants": ("product", "crm"),
            "rbac": ("product", "crm"),
            "audit": ("product", "crm"),
            "sessions": ("identity", "crm"),
            "security": ("identity", "admin"),
            "auth": ("identity", "crm"),
        }[group]
        if any(s in path for s in ("client-credentials", "introspect", "jwks")):
            client = "service"
        if "/profile" in path or "/me/" in path:
            owner = "mixed"
        sample = re.sub(r"\{[^}]+\}", "1", path)
        match = resolve(sample)
        assert getattr(match.func, "cls", None) == callback.cls, path
        actions = getattr(match.func, "actions", None)
        allowed = actions if actions is not None else vars(callback.cls)
        assert method.lower() in allowed or hasattr(callback.cls, method.lower()), path
        assert "trace" not in allowed and not hasattr(callback.cls, "trace"), path
        # Exercise dispatch without invoking any mutating business operation.
        probe = factory.generic("TRACE", sample)
        response = match.func(probe, *match.args, **match.kwargs)
        assert response.status_code in (401, 403, 405), (path, response.status_code)
        advertised = response["Allow"].split(", ")
        assert method in advertised and "TRACE" not in advertised, (path, advertised)
        routes[f"{method} {path}"] = [owner, client, callback.cls.__name__]

    models = {}
    for model in apps.get_models():
        if model.__module__.startswith("apps.") or model == get_user_model():
            models[model._meta.db_table] = {
                f.column: f.related_model._meta.db_table
                if f.related_model
                else f.get_internal_type()
                for f in model._meta.local_fields
            }
    contract = {
        "access_payload_fields_before_signing": sorted(refresh.access_token.payload),
        "roles": BASE_ROLES,
        "commands": sorted(
            p.stem for p in (auth / "apps").glob("*/management/commands/[!_]*.py")
        ),
        "routes": routes,
        "models": models,
    }
    print("paths, operations, models", len(schema["paths"]), len(routes), len(models))
    client = APIClient(HTTP_HOST="localhost")
    assert client.get("/api/v1/auth/me/").status_code in (401, 403)
    client.force_authenticate(user=user)
    assert client.get("/api/v1/auth/me/").status_code == 200

    # Treat the database and media as one synthetic checkpoint. Never persist keys.
    source = connection.connection
    avatar = Path("avatar.bin")
    avatar.write_bytes(b"synthetic avatar")
    UserProfile.objects.update_or_create(
        user=user, defaults={"avatar_url": "/media/avatar.bin"}
    )
    media = avatar.read_bytes()
    cipher = Fernet(Fernet.generate_key())
    started = time.monotonic()
    archive = cipher.encrypt(source.serialize())
    blob = cipher.encrypt(media)
    journal = [("UPDATE auth_user SET is_active=0 WHERE id=?", (user.pk,))]
    for sql, args in journal:
        source.execute(sql, args)
    restored = sqlite3.connect(":memory:")
    try:
        restored.deserialize(cipher.decrypt(archive))
        recovered = Path("recovered") / avatar.name
        recovered.parent.mkdir()
        recovered.write_bytes(cipher.decrypt(blob))
        assert digest(recovered.read_bytes()) == digest(media)
        for _ in range(2):
            for sql, args in journal:
                restored.execute(sql, args)
        assert not restored.execute("PRAGMA foreign_key_check").fetchall()
        for table, fields in models.items():
            columns = ",".join(f'quote("{field}")' for field in fields)
            query = f'SELECT {columns} FROM "{table}" ORDER BY 1'
            assert (
                source.execute(query).fetchall() == restored.execute(query).fetchall()
            ), table
        elapsed = time.monotonic() - started
        assert elapsed <= 900
        print("checkpoint + replay seconds", round(elapsed, 3))
    finally:
        restored.close()
    baseline = Path(__file__).with_suffix(".json")
    # drf-spectacular infers a different operationId prefix on Windows and POSIX.
    # Keep the complete schema fingerprint for each platform, including tags.
    platform = "windows" if os.name == "nt" else "posix"
    fingerprint = digest(json.dumps(schema, sort_keys=True, default=str).encode())
    reference = (
        json.loads(baseline.read_text(encoding="utf8")) if baseline.exists() else {}
    )
    hashes = reference.pop("schema_sha256", {})
    if sys.argv[1:] == ["--record"]:
        hashes[platform] = fingerprint
        contract["schema_sha256"] = hashes
        baseline.write_text(
            json.dumps(contract, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    else:
        assert fingerprint == hashes[platform], "OpenAPI drift"
        assert contract == reference, "contract drift"


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    auth = Path(__file__).resolve().parents[2] / "backend/auth"
    if (auth / ".env").exists() or (auth.parents[1] / ".git").exists():
        raise RuntimeError("Use an isolated git archive")
    sys.path.insert(0, str(auth))
    with TemporaryDirectory() as work, chdir(work):
        for key in list(os.environ):
            if key.upper() not in {
                "SYSTEMROOT",
                "PATH",
                "TEMP",
                "TMP",
                "WINDIR",
                "HOME",
            }:
                del os.environ[key]
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings.base",
            DATABASE_URL="sqlite:///:memory:",
            JWT_PRIVATE_KEY_PATH=str(Path(work) / "private.pem"),
            JWT_PUBLIC_KEY_PATH=str(Path(work) / "public.pem"),
        )
        runpy.run_path(str(auth / "scripts/generate_jwt_keys.py"))
        import django

        django.setup()
        exercise(auth)
