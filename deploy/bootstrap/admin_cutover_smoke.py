"""Run as an unprivileged user inside a fresh --network none test container."""

import os
import runpy
import secrets
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
AUTH = ROOT / "backend/auth"
OP = ROOT / "backend/operational"


def run(*args, **kwargs):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, **kwargs)


def exercise(work, service_env):
    import django

    sys.path.insert(0, str(AUTH))
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings.base",
        DJANGO_ALLOWED_HOSTS="testserver",
        DJANGO_DEBUG="True",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        JWT_PRIVATE_KEY_PATH=str(work / "private.pem"),
        JWT_PUBLIC_KEY_PATH=str(work / "public.pem"),
        DATABASE_URL="postgresql://pilot@127.0.0.1:55431/identity",
        REDIS_URL="redis://127.0.0.1:16379/0",
        TENANT_LIFECYCLE_ENABLED="true",
        OPERATIONAL_SERVICE_URL="http://127.0.0.1:18092",
        OPERATIONAL_INTERNAL_TOKEN=service_env["INTERNAL_TOKEN"],
        ADMIN_PILOT_URL="http://127.0.0.1:18091",
        ADMIN_PILOT_INTERNAL_TOKEN=service_env["ADMIN_PILOT_INTERNAL_TOKEN"],
    )
    runpy.run_path(str(AUTH / "scripts/generate_jwt_keys.py"))
    django.setup()
    from apps.rbac.models import MembershipRole
    from apps.tenants.admin_export import export_admin
    from apps.tenants.admin_facade import Unavailable, remote
    from apps.tenants.models import Tenant, TenantMembership
    from apps.tenants.services import create_owned_tenant
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import DatabaseError, connection
    from django.utils import timezone
    from rest_framework.test import APIClient

    call_command("migrate", verbosity=0, interactive=False)
    password = secrets.token_urlsafe(24)

    def actor(name):
        user = get_user_model().objects.create_user(
            username=name, email=f"{name}@example.com", password=password
        )
        user.profile.email_verified_at = timezone.now()
        user.profile.save()
        return user

    owner, other = actor("owner"), actor("other")
    tenant, first = create_owned_tenant(owner, "First")
    second, _ = create_owned_tenant(owner, "Second")
    member = TenantMembership.objects.create(tenant=tenant, user=other, status="active")
    MembershipRole.objects.create(
        membership=member, role=tenant.roles.get(code="MANAGER")
    )
    exported = work / "admin.json"
    export_admin(exported)
    run(
        sys.executable,
        "-m",
        "scripts.import_admin_v1",
        str(exported),
        "--apply",
        cwd=OP,
        env=service_env,
    )
    for _ in range(50):
        try:
            remote("status")
            break
        except Unavailable:
            time.sleep(0.2)

    def command(action):
        return call_command("admin_writer", action)

    assert "parity=True" in command("status")
    command("arm")
    try:
        Tenant.objects.filter(pk=tenant.pk).update(plan="starter")
    except DatabaseError:
        pass
    else:
        raise AssertionError("direct writer bypassed fence")

    def login(user, workspace):
        client = APIClient()
        response = client.post(
            "/api/v1/auth/login/",
            {"email": user.email, "password": password, "tenant_id": workspace.pk},
            format="json",
        )
        assert response.status_code == 200, response.status_code
        data = response.data["data"]
        client.credentials(HTTP_AUTHORIZATION="Bearer " + data["access"])
        return client, data

    prefix = f"/api/v1/tenants/{tenant.pk}/"
    client, _ = login(owner, tenant)
    stale, grants = login(other, tenant)
    assert "crm.manage" in grants["permissions"]
    assert client.patch(prefix, {"name": "Edited"}, format="json").status_code == 200
    assert "parity=False" in command("freeze")
    assert client.patch(prefix, {"name": "Blocked"}, format="json").status_code == 503
    assert "parity=True" in command("sync")
    assert "mode=product" in command("activate")

    # Lose the response after Operational commits. The local projection must
    # roll back, then the next locked request compensates exactly that proposal.
    def lose_ack(action, **body):
        state = remote(action, **body)
        if action == "prepare":
            raise Unavailable
        return state

    with patch("apps.tenants.admin_facade.remote", side_effect=lose_ack):
        assert (
            client.patch(prefix, {"name": "Unconfirmed"}, format="json").status_code
            == 503
        )
    assert remote("status")["pending"]
    assert "parity=True" in command("status")
    assert Tenant.objects.get(pk=tenant.pk).name == "Edited"
    assert not remote("status")["pending"]
    assert (
        client.patch(
            prefix + f"members/{first.pk}/", {"role_codes": ["VIEWER"]}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.get(
            f"/api/v1/tenants/{second.pk}/members/", HTTP_X_TENANT_ID=str(second.pk)
        ).status_code
        == 403
    )
    switched, _ = login(owner, second)
    assert switched.get(f"/api/v1/tenants/{second.pk}/members/").status_code == 200
    assert (
        client.patch(
            prefix + f"members/{member.pk}/", {"role_codes": ["VIEWER"]}, format="json"
        ).status_code
        == 200
    )
    assert stale.get("/api/v1/auth/me/").status_code == 401
    assert (
        "crm.manage"
        not in remote("status")["access"]["members"][str(member.pk)]["permissions"]
    )
    with patch(
        "apps.tenants.serializers.send_invitation_email", return_value=True
    ) as send:
        invite = client.post(
            prefix + "invite/",
            {"email": "new@example.com", "role_code": "VIEWER"},
            format="json",
        )
        assert invite.status_code == 201, invite.status_code
        send.assert_called_once()
    accept = {"token": invite.data["data"]["token"], "password": password}
    guest = APIClient()
    assert (
        guest.post(
            "/api/v1/tenants/invitations/accept/", accept, format="json"
        ).status_code
        == 200
    )
    assert (
        guest.post(
            "/api/v1/tenants/invitations/accept/", accept, format="json"
        ).status_code
        == 400
    )
    assert (
        client.post(
            prefix + "subscription/activate/", {"plan": "pro"}, format="json"
        ).status_code
        == 403
    )
    admin = APIClient()
    owner.is_superuser = True
    admin.force_authenticate(user=owner, token={"amr": "mfa"})
    plan = admin.post(prefix + "subscription/activate/", {"plan": "pro"}, format="json")
    assert (
        plan.status_code == 200 and plan.data["data"]["subscription"]["plan"] == "pro"
    )
    tenant.refresh_from_db()
    assert tenant.operational_runtime.plan == "pro"
    assert tenant.operational_runtime.status == "active"
    rotate = prefix + "runtime/rotate-ingest-key/"
    for expected in (200, 409):
        result = client.post(rotate, {}, format="json", HTTP_IDEMPOTENCY_KEY="repeat")
        assert result.status_code == expected, result.status_code
        if expected == 200:
            assert result["Cache-Control"] == "no-store"
    print("OK: product plan, HTTP runtime provisioning and single-use rotation")
    assert "parity=True" in command("freeze")
    assert "mode=auth" in command("rollback")
    assert "armed=False" in command("disarm")
    assert Tenant.objects.get(pk=tenant.pk).plan == "pro"
    assert member.membership_roles.get().role.code == "VIEWER"
    assert tenant.invitations.get().status == "accepted"
    assert client.get(prefix + "members/").status_code == 200
    connection.close()
    print(
        "OK: fence, forward delta, owner, tenant switch, revocation, invitation replay, plan and rollback"
    )


def main():
    if (
        not __debug__
        or not Path("/.dockerenv").exists()
        or set(os.listdir("/sys/class/net")) != {"lo"}
    ):
        raise RuntimeError("Use Docker --network none with assertions enabled")
    path = os.environ["PATH"]
    os.environ.clear()
    os.environ.update(PATH=path, HOME="/tmp", PYTHONDONTWRITEBYTECODE="1")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = dict(
            os.environ,
            ADMIN_PILOT_INTERNAL_TOKEN=secrets.token_urlsafe(),
            ADMIN_STAGING_DATABASE_URL="postgresql+psycopg://pilot@127.0.0.1:55432/kf_admin_stage_test",
        )
        from contextlib import ExitStack

        with ExitStack() as cleanup:
            for port, name in (
                ("55431", "identity"),
                ("55432", "kf_admin_stage_test"),
                ("55433", "runtime"),
            ):
                data = work / name
                run(
                    "initdb",
                    "-D",
                    data,
                    "-A",
                    "trust",
                    "-U",
                    "pilot",
                    "--no-locale",
                    "-E",
                    "UTF8",
                )
                run(
                    "pg_ctl",
                    "-D",
                    data,
                    "-l",
                    work / (name + ".log"),
                    "-o",
                    f"-p {port} -h 127.0.0.1 -k {work}",
                    "-w",
                    "start",
                )
                cleanup.callback(run, "pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
                run("createdb", "-h", "127.0.0.1", "-p", port, "-U", "pilot", name)
            redis = subprocess.Popen(
                [
                    "redis-server",
                    "--port",
                    "16379",
                    "--save",
                    "",
                    "--bind",
                    "127.0.0.1",
                ],
                cwd=work,
                stdout=subprocess.DEVNULL,
            )
            cleanup.callback(redis.wait)
            cleanup.callback(redis.terminate)
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.admin_pilot:app",
                    "--port",
                    "18091",
                    "--no-access-log",
                ],
                cwd=OP,
                env=env,
            )
            cleanup.callback(server.wait)
            cleanup.callback(server.terminate)
            env["INTERNAL_TOKEN"] = secrets.token_urlsafe()
            privacy_token = secrets.token_urlsafe()
            runtime = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--port",
                    "18092",
                    "--no-access-log",
                ],
                cwd=OP,
                env=dict(
                    os.environ,
                    TENANT_LIFECYCLE_ENABLED="true",
                    INTERNAL_TOKEN=env["INTERNAL_TOKEN"],
                    PRODUCT_PRIVACY_TOKEN=privacy_token,
                    DATABASE_URL="postgresql+psycopg://pilot@127.0.0.1:55433/runtime",
                ),
            )
            cleanup.callback(runtime.wait)
            cleanup.callback(runtime.terminate)
            exercise(work, env)
            if "--privacy" in sys.argv:
                from privacy_cutover_smoke import exercise_privacy

                exercise_privacy(work, privacy_token)
            if "--contact" in sys.argv:
                from contact_cutover_smoke import exercise_contact

                exercise_contact(OP, env["INTERNAL_TOKEN"])


if __name__ == "__main__":
    main()
