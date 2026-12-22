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

    actor.password = password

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

    # Operational accepts, then neither its answer nor the cancellation arrives. The local
    # projection must roll back, and the next operation reverts exactly that proposal.
    def lose_ack(action, **body):
        if action == "settle":
            raise Unavailable
        state = remote(action, **body)
        if action == "change":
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
        not in remote("lookup", memberships=[member.pk])["members"][str(member.pk)]["permissions"]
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
    exercise_concurrency(client, owner, tenant, second, login)
    exercise_lifecycle(owner, tenant, actor, login)
    assert "parity=True" in command("status")
    assert "parity=True" in command("freeze")
    assert "mode=auth" in command("rollback")
    assert "armed=False" in command("disarm")
    assert Tenant.objects.get(pk=tenant.pk).plan == "pro"
    assert member.membership_roles.get().role.code == "VIEWER"
    assert tenant.invitations.get(email="new@example.com").status == "accepted"
    assert client.get(prefix + "members/").status_code == 200
    connection.close()
    print(
        "OK: fence, forward delta, owner, tenant switch, revocation, invitation replay, plan and rollback"
    )


def exercise_concurrency(client, owner, tenant, second, login):
    """Real transactions in parallel: isolation between tenants and a single last owner."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from apps.rbac.models import MembershipRole
    from apps.tenants import admin_facade as facade
    from apps.tenants.models import Tenant, TenantMembership
    from django.contrib.auth import get_user_model
    from django.db import connection

    original = facade.remote
    elsewhere, _ = login(owner, second)
    client, _ = login(owner, tenant)
    prefix = f"/api/v1/tenants/{tenant.pk}/"

    def call(request):
        try:
            return request().status_code
        finally:
            connection.close()

    # The first tenant's change stays open while another tenant works normally.
    held, release = threading.Event(), threading.Event()

    def slow(action, **body):
        result = original(action, **body)
        if action == "change" and body["items"][0]["new"]["id"] == tenant.pk:
            held.set()
            assert release.wait(20)
        return result

    with patch.object(facade, "remote", slow), ThreadPoolExecutor(2) as pool:
        first = pool.submit(call, lambda: client.patch(prefix, {"name": "Slow"}, format="json"))
        assert held.wait(20)
        other = pool.submit(call, lambda: elsewhere.patch(
            f"/api/v1/tenants/{second.pk}/", {"name": "Quick"}, format="json"))
        try:
            assert other.result(timeout=10) == 200
            assert not first.done()
        finally:
            release.set()
        assert first.result(timeout=20) == 200
    print("OK: a slow change in one tenant does not hold another")

    # Two owners demote each other at once. Both pass Django's check, only one may win.
    peer = TenantMembership.objects.get(tenant=tenant, user__username="other")
    mine = TenantMembership.objects.get(tenant=tenant, user=owner)
    assert client.patch(
        prefix + f"members/{peer.pk}/", {"role_codes": ["TENANT_OWNER"]}, format="json"
    ).status_code == 200
    rival, _ = login(get_user_model().objects.get(username="other"), tenant)
    barrier = threading.Barrier(2)

    def together(action, **body):
        if action == "change":
            try:
                barrier.wait(5)
            except threading.BrokenBarrierError:
                pass
        return original(action, **body)

    with patch.object(facade, "remote", together), ThreadPoolExecutor(2) as pool:
        results = [
            pool.submit(call, lambda a=actor, m=target: a.patch(
                prefix + f"members/{m.pk}/", {"role_codes": ["VIEWER"]}, format="json"))
            for actor, target in ((client, peer), (rival, mine))
        ]
        codes = sorted(result.result(timeout=40) for result in results)
    owners = MembershipRole.objects.filter(membership__tenant=tenant, role__code="TENANT_OWNER")
    assert codes[0] == 200 and codes[1] >= 400 and owners.count() == 1, (codes, owners.count())
    survivor, demoted = (mine, peer) if owners.get().membership_id == mine.pk else (peer, mine)
    MembershipRole.objects.filter(membership=survivor).get()
    if survivor is peer:
        rival, _ = login(peer.user, tenant)
        assert rival.patch(
            prefix + f"members/{mine.pk}/", {"role_codes": ["TENANT_OWNER"]}, format="json"
        ).status_code == 200
        client, _ = login(owner, tenant)
        assert client.patch(
            prefix + f"members/{peer.pk}/", {"role_codes": ["VIEWER"]}, format="json"
        ).status_code == 200

    # The process dies after Django commits. The outcome is confirmed later, never reverted.
    def silent(action, **body):
        if action == "settle":
            raise facade.Unavailable
        return original(action, **body)

    client, _ = login(owner, tenant)
    with patch.object(facade, "remote", silent):
        assert client.patch(prefix, {"name": "Committed"}, format="json").status_code == 200
    assert original("status")["pending"]
    assert client.patch(prefix, {"name": "After"}, format="json").status_code == 200
    assert not original("status")["pending"]
    assert Tenant.objects.get(pk=tenant.pk).name == "After"
    print("OK: concurrent owners keep one, and an unconfirmed commit survives")


def exercise_lifecycle(owner, tenant, actor, login):
    """A company created, purged and a person deleted while the product is the writer."""
    from datetime import timedelta

    from apps.audit.management.commands.run_iam_retention import _purge_due
    from apps.tenants import admin_facade as facade
    from apps.tenants import admin_fence
    from apps.tenants.models import Tenant, TenantInvitation, TenantMembership
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.db import DatabaseError, transaction
    from django.utils import timezone
    from rest_framework.test import APIClient

    def through_facade(operation):
        with transaction.atomic():
            facade.lock()
            facade.start_capture()
            result = operation()
            facade.publish(admin_fence.drain())
        return result

    try:
        get_user_model().objects.create_user(username="outside")
    except DatabaseError:
        pass
    else:
        raise AssertionError("a person was created outside the facade")
    founder = through_facade(lambda: actor("founder"))
    client = APIClient()
    signed = client.post("/api/v1/auth/login/", {"email": founder.email, "password": actor.password}, format="json")
    assert signed.status_code == 200, signed.status_code
    client.credentials(HTTP_AUTHORIZATION="Bearer " + signed.data["data"]["access"])
    created = client.post("/api/v1/tenants/onboarding/", {"name": "Third", "legal_name": "Third"}, format="json")
    assert created.status_code in (200, 201), (created.status_code, created.data)
    third = Tenant.objects.get(name="Third")
    own = TenantMembership.objects.get(tenant=third, user=founder)
    decision = facade.remote("lookup", memberships=[own.pk])["members"][str(own.pk)]
    assert decision["roles"] == ["TENANT_OWNER"]
    print("OK: onboarding in product mode")

    now = timezone.now()
    through_facade(lambda: Tenant.objects.filter(pk=third.pk).update(
        status="pending_purge", pending_purge_at=now - timedelta(days=31), purge_after=now - timedelta(days=1)))
    settings.TENANT_LIFECYCLE_PURGE_TOKEN = "synthetic"
    receipt = {"purged": True, "auth_tenant_id": third.pk}
    with patch("apps.tenants.lifecycle.command", return_value=receipt):
        assert _purge_due(third.pk, now)
    assert not Tenant.objects.filter(pk=third.pk).exists()
    assert str(third.pk) not in facade.remote("lookup", tenants=[third.pk])["plans"]

    # Deleting a person clears who invited, in rows of a tenant they do not belong to.
    invitation = through_facade(lambda: TenantInvitation.objects.create(
        tenant=tenant, email="later@example.com", token_hash="synthetic", role_code="VIEWER",
        invited_by=founder, expires_at=now + timedelta(days=1)))
    through_facade(founder.delete)
    invitation.refresh_from_db()
    assert invitation.invited_by_id is None
    print("OK: purge and personal deletion keep both sides equal")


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
            PRODUCT_ADMIN_DATABASE_URL="postgresql+psycopg://pilot@127.0.0.1:55432/product_admin",
        )
        from contextlib import ExitStack

        with ExitStack() as cleanup:
            for port, name in (
                ("55431", "identity"),
                ("55432", "product_admin"),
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
