"""F5-03 to F5-05 on PostgreSQL: what replaces the facades of Auth and Django Admin, for people of KronIAM."""

import base64
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pyvips
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.internal import identity as route
from app.api.v1 import contact
from app.core import rate_limit
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import CurrentPrincipal, get_current_principal
from app.main import app
from app.public_models.landing_message import LandingMessage
from app.public_models.lifecycle_job import LifecycleJob
from app.public_models.product_media import ProductMedia
from app.public_models.product_privacy import ProductErasure, ProductProfile
from app.public_models.system_event import SystemEvent
from app.public_models.tenant_runtime import TenantRuntime
from app.services import account, admin_snapshot as s, companies, platform_admin, product_media, team, tenant_lifecycle
from app.services.audit_event_catalog import EVENTS
from app.services.company_store import Refused, installation, invitation_access, is_administrator, people, session_of, signed_in
from app.services.identity_authority import Denied, external_context, links
from test_companies import ISSUER, CompanyCase, someone

CONNECTOR = "http://connector.invalid"


def drawing(width=40, height=30, kind=".png", **options):
    return pyvips.Image.black(width, height, bands=3).copy(interpretation="srgb").write_to_buffer(kind, **options)


class PlatformCase(CompanyCase):
    def setUp(self):
        self.settings = Settings(
            _env_file=None, external_identity_enabled=False, external_identity_issuer=ISSUER, bff_caller_token="synthetic-bff",
            baileys_service_url=CONNECTOR, baileys_service_token="synthetic", contact_notify_to="",
        )
        # Only what the routes read: the profile itself has its own tests.
        self.settings.external_identity_enabled = True
        self.factory = sessionmaker(self.engine)
        with self.engine.begin() as conn:
            conn.execute(installation.delete())
        self.chief = someone("jefa" + uuid4().hex[:6])
        signed_in(self.engine, self.chief, self.chief.email)

    def as_(self, person, tenant, permissions=None, given=False):
        """A client with the live context of that person, as the BFF brings them."""
        found = external_context(self.engine, person.issuer, person.subject, tenant, person.issued_at)
        principal = CurrentPrincipal(
            str(found["actor_id"]), tenant, str(found["membership_id"]), found["roles"],
            found["permissions"] if permissions is None else permissions, found["subscription"],
            {"iss": ISSUER, "second_factor_at": int(time.time()) if given is False else given},
        )
        return self.client({get_current_principal: lambda: principal})

    def client(self, overrides=()):
        def session():
            with self.factory() as db:
                yield db

        app.dependency_overrides = {get_db: session, get_settings: lambda: self.settings, **dict(overrides)}
        self.addCleanup(app.dependency_overrides.clear)
        patched = patch.object(route, "store", lambda: self.engine)
        patched.start()
        self.addCleanup(patched.stop)
        return TestClient(app, base_url="https://crm.example.test")

    def code(self, response):
        return response.status_code, response.json().get("error_code", "").split("_", 2)[-1]

    def platform(self, action, person=None, given=True, **data):
        person = person or self.chief
        body = {"issuer": person.issuer, "subject": person.subject, "issued_at": person.issued_at, "input": data,
                "second_factor_at": int(time.time()) if given is True else given}
        return self.client().post(f"/internal/identity/v1/platform/{action}", json=body, headers={"X-Internal-Token": "synthetic-bff"})

    def events(self, tenant):
        with Session(self.engine) as db:
            return db.execute(select(SystemEvent.event_type, SystemEvent.payload).where(SystemEvent.auth_tenant_id == tenant)).all()


class WorkspaceTests(PlatformCase):
    QR = "data:image/png;base64,AAAA"

    def snapshot(self, status="qr_pending", seconds=60, **changes):
        now = datetime.now(UTC)
        return {"status": status, "qr": self.QR, "secret": "never", "diagnostics": {
            "status_changed_at": now.isoformat(), "retry_attempts": 0, "retry_limit": 5, "retry_exhausted": False, "next_action": "scan",
            "qr_expires_at": (now + timedelta(seconds=seconds)).isoformat(), "internal": "never",
        }, **changes}

    def test_whatsapp_shows_only_a_code_that_works(self):
        owner, _, tenant = self.company()
        client = self.as_(owner, tenant)
        with patch.object(tenant_lifecycle, "connector") as connector:
            connector.return_value = self.snapshot()
            found = client.get("/api/v1/company/whatsapp")
            self.assertEqual((found.json()["data"]["qr"], found.headers["cache-control"]), (self.QR, "no-store"))
            self.assertNotIn("never", found.text)
            for bad in (self.snapshot(seconds=-1), self.snapshot("connected"), self.snapshot(qr="data:text/html;base64,AAAA"),
                        self.snapshot(diagnostics=None)):
                connector.return_value = bad
                self.assertNotIn("qr", client.get("/api/v1/company/whatsapp").json()["data"])
            connector.return_value = {"status": "invented"}
            self.assertEqual(self.code(client.get("/api/v1/company/whatsapp")), (503, "WHATSAPP_UNAVAILABLE"))

    def test_whatsapp_starts_once_and_says_why_it_cannot(self):
        owner, _, tenant = self.company()
        client, states = self.as_(owner, tenant), []

        def connector(settings, tenant_id, method):
            self.assertEqual(tenant_id, tenant)
            states.append(method)
            return self.snapshot("connecting" if "POST" in states else "disconnected")

        with patch.object(tenant_lifecycle, "connector", connector):
            for _ in range(3):
                self.assertEqual(client.post("/api/v1/company/whatsapp", headers={"Idempotency-Key": "a"}).json()["data"]["status"], "connecting")
        self.assertEqual(states.count("POST"), 1)
        with patch.object(tenant_lifecycle, "connector", side_effect=HTTPException(503)):
            self.assertEqual(self.code(client.delete("/api/v1/company/whatsapp")), (503, "WHATSAPP_UNAVAILABLE"))
        # The order is kept: the worker finishes it.
        with self.factory() as db:
            self.assertEqual(db.scalar(select(LifecycleJob.state).where(LifecycleJob.tenant_id == tenant, LifecycleJob.operation == "stop")), "pending")
        self.settings.baileys_service_url = ""
        self.assertEqual(self.code(client.get("/api/v1/company/whatsapp")), (503, "WHATSAPP_DISABLED"))
        self.settings.baileys_service_url = CONNECTOR
        with self.factory.begin() as db:
            db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant)).status = "pending"
        self.assertEqual(self.code(client.post("/api/v1/company/whatsapp")), (409, "WHATSAPP_WORKSPACE_NOT_READY"))
        for method in ("get", "post", "delete"):
            self.assertEqual(getattr(self.as_(owner, tenant, ["crm.manage"]), method)("/api/v1/company/whatsapp").status_code, 403)

    def test_the_key_of_the_channels_is_shown_once(self):
        owner, actor, tenant = self.company()
        other = self.company()[2]
        client, address = self.as_(owner, tenant), "/api/v1/company/ingest-key"
        shown = client.get("/api/v1/company/workspace").json()["data"]
        self.assertEqual(set(shown), {"tenant_code", "status", "plan", "provisioned_at"})

        def digests():
            with self.factory() as db:
                return dict(db.execute(select(TenantRuntime.auth_tenant_id, TenantRuntime.ingest_key_hash)).all())

        before = digests()
        made = client.post(address, headers={"Idempotency-Key": "once"})
        self.assertTrue(made.json()["data"]["ingest_key"].startswith("xik_"))
        self.assertEqual((made.json()["data"]["tenant_code"], made.headers["cache-control"]), (shown["tenant_code"], "no-store"))
        after = digests()
        self.assertEqual({key for key in before if before[key] != after[key]}, {tenant})
        self.assertNotEqual(other, tenant)
        self.assertEqual(client.post(address, headers={"Idempotency-Key": "once"}).status_code, 409)
        self.assertEqual(self.as_(owner, tenant, given=int(time.time()) - 3600).post(address).status_code, 403)
        self.assertEqual(self.as_(owner, tenant, ["tenants.read"]).post(address).status_code, 403)
        self.assertEqual(digests(), after)
        self.assertIn(("company.key.rotated", actor), [(event, payload.get("actor_id")) for event, payload in self.events(tenant)])

    def test_the_record_of_a_company_is_only_its_own(self):
        owner, actor, tenant = self.company()
        stranger, _, other = self.company()
        self.platform("plan", tenant_id=tenant, plan="pro")
        found = self.as_(owner, tenant).get("/api/v1/company/audit").json()["data"]["items"]
        self.assertEqual({item["company_id"] for item in found}, {tenant})
        self.assertEqual({item["event"]: item["actor"] for item in found}["company.created"], owner.name)
        self.assertNotIn(self.chief.name, repr(found))
        self.assertNotIn("schema_name", repr(found))
        self.assertEqual(self.as_(owner, tenant, ["tenants.read"]).get("/api/v1/company/audit").status_code, 403)
        self.assertEqual({item["company_id"] for item in self.as_(stranger, other).get("/api/v1/company/audit").json()["data"]["items"]}, {other})


class PictureTests(PlatformCase):
    def test_a_picture_is_written_again_and_has_a_new_address(self):
        owner, actor, tenant = self.company()
        client = self.as_(owner, tenant)
        seen = []
        for kind, mime in ((".png", "image/png"), (".jpg", "image/jpeg"), (".webp", "image/webp")):
            content = drawing(1600, 900, kind)
            for path, side in (("/api/v1/me/avatar", 512), ("/api/v1/company/logo", 800)):
                made = client.put(path, files={"image": ("a", content, mime)}).json()["data"]
                url = made.get("avatar_url") or made["logo_url"]
                picture = client.get(url)
                self.assertEqual((picture.status_code, picture.headers["content-type"]), (200, "image/webp"))
                image = pyvips.Image.new_from_buffer(picture.content, "")
                self.assertEqual((image.width, image.get("vips-loader")), (side, "webpload_buffer"))
                seen.append(url)
        # The earlier ones stop working.
        self.assertEqual([client.get(url).status_code for url in seen], [404] * 4 + [200] * 2)
        self.assertEqual(session_of(self.engine, owner)["avatar_url"], seen[-2])
        self.assertEqual(session_of(self.engine, owner)["tenants"][0]["logo_url"], seen[-1])
        self.assertEqual(client.delete("/api/v1/me/avatar").json()["data"]["avatar_url"], "")
        self.assertEqual(client.delete("/api/v1/company/logo").json()["data"]["logo_url"], "")
        self.assertEqual(client.get(seen[-1]).status_code, 404)
        for name in ("..%2f..%2fetc%2fpasswd", "x.webp", "A" * 32 + ".webp", "' OR 1=1--.webp"):
            self.assertEqual(client.get(f"/media/{name}").status_code, 404)

    def test_what_is_not_a_picture_is_refused(self):
        bomb = drawing(6000, 6000)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><script>alert(1)</script></svg>'
        for raw, mime, code in (
            (svg, "image/svg+xml", "IMAGE_TYPE"), (svg, "image/png", "IMAGE_INVALID"), (b"", "image/png", "IMAGE_INVALID"),
            (drawing()[:60], "image/png", "IMAGE_INVALID"), (bomb, "image/png", "IMAGE_TOO_LARGE"),
            (b"x" * (product_media.MAX_BYTES + 1), "image/png", "IMAGE_TOO_LARGE"),
        ):
            with self.subTest(code=code, size=len(raw)), self.assertRaises(Refused) as error:
                product_media.encode(raw, mime, "logo")
            self.assertEqual(error.exception.code, code)
        owner, _, tenant = self.company()
        guest = self.member(self.session(owner)["actor_id"], tenant, "VIEWER")[0]
        self.assertEqual(self.as_(guest, tenant).put("/api/v1/company/logo", files={"image": ("a", drawing(), "image/png")}).status_code, 403)


class AccountTests(PlatformCase):
    def test_the_profile_is_of_each_person(self):
        owner, actor, tenant = self.company()
        guest, _, _ = self.member(actor, tenant)
        client = self.as_(owner, tenant)
        found = client.get("/api/v1/me").json()["data"]
        self.assertEqual((found["email"], found["display_name"], found["timezone"]), (owner.email, owner.name, "America/Santiago"))
        self.assertEqual(client.patch("/api/v1/me", json={"phone": "+56 9 1234"}).json()["data"]["phone"], "+56 9 1234")
        self.assertEqual(client.patch("/api/v1/me", json={"locale": "en-US"}).json()["data"]["phone"], "+56 9 1234")
        # What belongs to KronIAM is not changed here.
        for bad in ({"email": "x@example.test"}, {"display_name": "x"}, {"phone": "<b>"}, {"timezone": "a b"}, {"locale": "x"}):
            self.assertEqual(client.patch("/api/v1/me", json=bad).status_code, 422)
        self.assertEqual(self.as_(guest, tenant).get("/api/v1/me").json()["data"]["phone"], "")

    def test_a_copy_has_everything_of_that_person_and_nothing_of_others(self):
        owner, actor, tenant = self.company()
        guest, _, _ = self.member(actor, tenant)
        self.write(guest.email)
        self.write(owner.email)
        found = account.export(self.engine, guest)
        self.assertEqual([(c["id"], c["roles"]) for c in found["companies"]], [(tenant, ["VENDEDOR"])])
        self.assertEqual([m["email"] for m in found["contact_messages"]], [guest.email])
        self.assertEqual({a["event"] for a in found["activity"]}, {"team.invitation.accepted"})
        self.assertIn("KronIAM", found["identity_provider"]["notice"])
        self.assertNotIn(owner.email, repr(found))
        # Without proof of the address, its messages are of somebody else. Without a company there is still a copy.
        stranger = someone(email=owner.email, verified=False)
        self.assertEqual(account.export(self.engine, stranger)["contact_messages"], [])

    def write(self, email):
        with self.factory.begin() as db:
            contact.landing.execute(db, "submit", {"key": str(uuid4()), "form": {
                "name": "Ana", "email": email, "message": "Hola", "accept_terms": True, "privacy_notice_version": "v1"}}, self.settings)

    def test_leaving_removes_the_person_and_not_the_company(self):
        owner, actor, tenant = self.company()
        guest, member, _ = self.member(actor, tenant)
        client = self.as_(guest, tenant)
        client.patch("/api/v1/me", json={"phone": "+56 9 1234"})
        client.put("/api/v1/me/avatar", files={"image": ("a", drawing(), "image/png")})
        self.write(guest.email)
        for given in (None, int(time.time())):
            self.refused("LAST_OWNER_REQUIRED", account.erase, owner, given)
        self.refused("RECENT_SECOND_FACTOR_REQUIRED", account.erase, guest, int(time.time()) - 3600)
        for _ in range(2):  # Repeating it changes nothing.
            self.assertEqual(account.erase(self.engine, guest, None), {"erased": True})
        with Session(self.engine) as db:
            for table in (ProductProfile, ProductMedia, LandingMessage):
                self.assertEqual(db.query(table).filter(table.owner_id == member if table is ProductMedia else (
                    table.user_id == member if table is ProductProfile else table.email == guest.email)).count(), 0)
        everything = repr([self.rows(table) for table in (people, s.invitations, invitation_access, links)])
        self.assertNotIn(guest.email, everything)
        self.assertNotIn(guest.subject, everything)
        self.assertEqual(self.session(owner)["tenants"][0]["tenant_id"], tenant)
        # Whoever comes back is someone new.
        self.assertEqual(self.session(guest), {"actor_id": None, "tenants": []})
        self.refused("COMPANY_NOT_FOUND", companies.privacy_profile, "no-existe")

    def test_a_restored_copy_does_not_bring_them_back(self):
        _, actor, tenant = self.company()
        guest, member, seat = self.member(actor, tenant)
        tables = (s.actors, s.memberships, links, people)
        keep = {table: self.rows(table, (table.c.actor_id if "actor_id" in table.c else table.c.user_id if "user_id" in table.c else table.c.id) == member)[0] for table in tables}
        account.erase(self.engine, guest, None)
        self.assertEqual(account.reapply(self.engine), 0)
        with self.engine.begin() as conn:
            for table, row in keep.items():
                key = list(table.primary_key.columns)[0]
                conn.execute(table.update().where(key == row[key.name]).values(**row))
        self.assertEqual(self.session(guest)["tenants"][0]["tenant_id"], tenant)
        self.assertEqual((account.reapply(self.engine), account.reapply(self.engine)), (1, 0))
        self.assertEqual(self.session(guest), {"actor_id": None, "tenants": []})
        with Session(self.engine) as db:
            self.assertIsNotNone(db.get(ProductErasure, member))

    def test_the_only_administrator_cannot_leave(self):
        self.refused("LAST_ADMINISTRATOR", account.erase, self.chief, int(time.time()))


class ContactTests(PlatformCase):
    FORM = {"name": "Ana", "email": "Ana@Example.test", "company": "", "phone": "+56 9", "message": "Quiero saber más; ¿pueden\nllamarme?", "accept_terms": True}

    def setUp(self):
        super().setUp()
        rate_limit._limiter = None
        self.settings.contact_rate_limit_per_minute = 100

    def send(self, client, form=None, token=None, **changes):
        token = token or client.get("/api/v1/contact/csrf").json()["data"]["csrfToken"]
        return client.post("/api/v1/contact/messages", json={**self.FORM, **(form or {}), **changes}, headers={"X-CSRFToken": token})

    def stored(self):
        with Session(self.engine) as db:
            return db.scalars(select(LandingMessage).where(func.lower(LandingMessage.email) == "ana@example.test")).all()

    def test_one_message_with_its_receipt(self):
        client, submission, before = self.client(), uuid4().hex, {row.id for row in self.stored()}
        first, again = (self.send(client, submission_id=submission) for _ in range(2))
        self.assertEqual((first.status_code, first.json()["data"]["id"]), (201, again.json()["data"]["id"]))
        self.assertEqual(self.send(client, submission_id=submission, message="Otra cosa").status_code, 409)
        (row,) = [row for row in self.stored() if row.id not in before]
        self.assertEqual((row.message, row.status, row.delivery), (self.FORM["message"], "new", "disabled"))
        self.settings.contact_mode = "paused"
        self.assertEqual(self.send(client).status_code, 503)

    def test_the_form_belongs_to_the_page_that_shows_it(self):
        client, before = self.client(), len(self.stored())
        answer = client.get("/api/v1/contact/csrf")
        for part in ("__Host-", "HttpOnly", "Secure", "SameSite=strict"):
            self.assertIn(part, answer.headers["set-cookie"])
        self.assertNotIn(client.cookies[contact.COOKIE], answer.text)
        self.assertEqual(self.code(self.send(client, token="invented")), (403, "CSRF_FAILED"))
        self.assertEqual(self.send(client, token=client.cookies[contact.COOKIE]).status_code, 403)
        client.cookies.clear()
        self.assertEqual(self.send(client, token=answer.json()["data"]["csrfToken"]).status_code, 403)
        for bad in ({"name": ""}, {"name": "<b>x</b>"}, {"message": "a\x00b"}, {"message": "x" * 2001}, {"email": "x"}, {"phone": "abc"},
                    {"accept_terms": False}, {"status": "archived"}, {"ip_address": "1.1.1.1"}, {"submission_id": "x"}):
            with self.subTest(bad):
                self.assertEqual(self.send(client, bad).status_code, 422)
        self.assertEqual(client.post("/api/v1/contact/messages", content=b"x" * 1_100_000).status_code, 413)
        self.assertEqual(len(self.stored()), before)

    def test_a_flood_stops(self):
        self.settings.contact_rate_limit_per_minute = 2
        client = self.client()
        self.assertEqual([self.send(client).status_code for _ in range(3)], [201, 201, 429])

    def test_the_privacy_notice_of_a_company_is_public(self):
        owner, _, tenant = self.company()
        slug = self.session(owner)["tenants"][0]["slug"]
        found = self.client().get(f"/api/v1/public/privacy-profile/{slug}").json()["data"]
        self.assertEqual(set(found), {"slug", "name", "legal_name", "country", "privacy_jurisdiction", "dpo_contact_email", "privacy_policy_url"})
        self.assertEqual(self.client().get("/api/v1/public/privacy-profile/no-existe").status_code, 404)


class AdministrationTests(PlatformCase):
    def test_only_the_administrator_with_a_second_factor(self):
        owner, _, tenant = self.company()
        needs = {"companies": {}, "plan": {"tenant_id": tenant, "plan": "pro"}, "status": {"tenant_id": tenant, "status": "suspended"},
                 "purge": {"tenant_id": tenant, "slug": "x"}, "messages": {}, "review-message": {"message_id": "1", "status": "new"},
                 "export-contact": {"email": "x@example.test"}, "erase-contact": {"email": "x@example.test"}, "audit": {}}
        self.assertEqual(set(needs), set(route.PLATFORM))
        old, before = int(time.time()) - 3600, self.untouched(tenant)
        for action, data in needs.items():
            with self.subTest(action):
                self.assertEqual(self.code(self.platform(action, owner, **data)), (403, "IDENTITY_DENIED"))
                self.assertEqual(self.code(self.platform(action, given=None, **data)), (403, "SECOND_FACTOR_REQUIRED"))
                stale = self.platform(action, given=old, **data)
                if route.PLATFORM[action][2]:
                    self.assertEqual(self.code(stale), (403, "RECENT_SECOND_FACTOR_REQUIRED"))
                self.assertEqual(self.platform(action, unknown=1).status_code, 422)
        self.assertEqual(self.untouched(tenant), before)
        self.assertEqual(self.platform("invented").status_code, 404)
        # Not with the credential of another service either.
        self.assertEqual(self.client().post("/internal/identity/v1/platform/companies", json={}, headers={"X-Internal-Token": "x"}).status_code, 401)

    def test_plans(self):
        owner, _, tenant = self.company()
        for plan, status in (("pro", "active"), ("pro", "active"), ("free", "free")):
            self.assertEqual(self.platform("plan", tenant_id=tenant, plan=plan).json()["data"], {"tenant_id": tenant, "plan": plan, "status": status})
            self.assertEqual(self.session(owner)["tenants"][0]["subscription"]["plan"], plan)
            with self.factory() as db:
                self.assertEqual(tenant_lifecycle.runtime_for(db, tenant).plan, plan)
        self.assertEqual([event for event, _ in self.events(tenant)].count("company.plan.changed"), 2)
        self.assertEqual(self.code(self.platform("plan", tenant_id=5, plan="pro")), (404, "COMPANY_NOT_FOUND"))
        # It does not open the company to them.
        with self.assertRaises(Denied):
            external_context(self.engine, self.chief.issuer, self.chief.subject, tenant, self.chief.issued_at)
        listed = self.platform("companies", search=self.session(owner)["tenants"][0]["slug"]).json()["data"]["items"]
        self.assertEqual([(c["id"], c["plan"], c["people"], c["workspace"]) for c in listed], [(tenant, "free", 1, "active")])
        self.assertNotIn(owner.email, repr(listed))

    def test_suspending_closes_everything_and_can_be_undone(self):
        owner, _, tenant = self.company()
        other = self.company()[2]
        before = self.untouched(other)
        self.platform("status", tenant_id=tenant, status="suspended")
        with self.assertRaises(Denied):
            external_context(self.engine, owner.issuer, owner.subject, tenant, owner.issued_at)
        with self.factory() as db:
            self.assertEqual(tenant_lifecycle.runtime_for(db, tenant).status, "suspended")
        self.assertEqual(self.code(self.platform("plan", tenant_id=tenant, plan="pro")), (409, "COMPANY_NOT_ACTIVE"))
        # Until its WhatsApp is closed it does not open again.
        self.assertEqual(self.code(self.platform("status", tenant_id=tenant, status="active")), (409, "COMPANY_BUSY"))
        with patch.object(tenant_lifecycle, "connector", return_value={"status": "disconnected"}):
            tenant_lifecycle.retry_connectors(self.factory, self.settings)
        self.assertEqual(self.platform("status", tenant_id=tenant, status="active").json()["data"]["status"], "active")
        self.assertEqual(self.session(owner)["tenants"][0]["tenant_id"], tenant)
        self.assertEqual(self.untouched(other), before)
        self.assertLessEqual({event for event, _ in self.events(tenant) if not event.startswith("tenant.")}, set(EVENTS))

    def test_a_purge_waits_and_leaves_nothing(self):
        owner, actor, tenant = self.company()
        self.member(actor, tenant)
        self.invite(actor, tenant, "pendiente@example.test")
        other = self.company()[2]
        before, slug = self.untouched(other), self.session(owner)["tenants"][0]["slug"]
        with self.factory() as db:
            schema = tenant_lifecycle.runtime_for(db, tenant).schema_name
        self.settings.baileys_service_url = ""
        self.assertEqual(self.code(self.platform("status", tenant_id=tenant, status="pending_purge")), (409, "COMPANY_STATUS"))
        for status in ("suspended", "pending_purge", "suspended", "pending_purge"):
            found = self.platform("status", tenant_id=tenant, status=status).json()["data"]
        self.assertGreater(datetime.fromisoformat(found["purge_after"]), datetime.now(UTC) + timedelta(days=29))
        self.assertEqual(self.code(self.platform("purge", tenant_id=tenant, slug=slug)), (409, "PURGE_TOO_SOON"))
        with self.engine.begin() as conn:
            start = datetime.now(UTC) - timedelta(days=31)
            conn.execute(s.tenants.update().where(s.tenants.c.id == tenant).values(
                pending_purge_at=start.isoformat(), purge_after=(start + timedelta(days=30)).isoformat()))
        self.assertEqual(self.code(self.platform("purge", tenant_id=tenant, slug="otra")), (422, "PURGE_NOT_CONFIRMED"))
        self.assertTrue(inspect(self.engine).has_schema(schema))
        self.assertTrue(self.platform("purge", tenant_id=tenant, slug=slug).json()["data"]["purged"])
        self.assertFalse(inspect(self.engine).has_schema(schema))
        self.assertEqual([rows for rows in self.untouched(tenant).values() if rows], [])
        self.assertEqual(self.untouched(other), before)
        self.assertEqual(self.code(self.platform("purge", tenant_id=tenant, slug=slug)), (404, "COMPANY_NOT_FOUND"))
        kept = [item["event"] for item in self.platform("audit", tenant_id=tenant).json()["data"]["items"]]
        self.assertEqual(kept[0], "company.purged")
        self.assertIn("tenant.purged", kept)

    def test_suspending_their_own_company_does_not_leave_nobody(self):
        tenant = self.company(self.chief)[2]
        self.platform("status", tenant_id=tenant, status="suspended")
        self.assertEqual(session_of(self.engine, self.chief)["tenants"], [])
        self.assertTrue(session_of(self.engine, self.chief)["administrator"])
        with patch.object(tenant_lifecycle, "connector", return_value={"status": "disconnected"}):
            tenant_lifecycle.retry_connectors(self.factory, self.settings)
        self.assertEqual(self.platform("status", tenant_id=tenant, status="active").status_code, 200)

    def test_the_messages_of_the_public_site(self):
        email = f"{uuid4().hex[:8]}@example.test"
        AccountTests.write(self, email)
        (item,) = [m for m in self.platform("messages").json()["data"]["items"] if m["email"] == email]
        self.assertEqual(self.platform("review-message", message_id=item["id"], status="archived").json()["data"]["status"], "archived")
        self.assertIn(item["id"], [m["id"] for m in self.platform("messages", status="archived").json()["data"]["items"]])
        self.assertEqual(self.platform("export-contact", email=email).json()["data"]["count"], 1)
        self.assertEqual(self.platform("erase-contact", email=email).json()["data"]["deleted"], 1)
        self.assertEqual(self.platform("export-contact", email=email).json()["data"]["count"], 0)
        recorded = self.platform("audit").json()["data"]["items"]
        self.assertIn("platform.contact.erased", [item["event"] for item in recorded])
        self.assertNotIn(email, repr(recorded))

    def test_the_server_designates_another(self):
        guest, _, tenant = self.company()
        self.assertTrue(platform_admin.designate(self.engine, guest.email.upper()))
        self.assertFalse(platform_admin.designate(self.engine, guest.email))
        self.assertTrue(is_administrator(self.engine, guest.issuer, guest.subject))
        self.assertEqual(len(platform_admin.administrators(self.engine)), 2)
        with self.assertRaises(ValueError):
            platform_admin.designate(self.engine, "nobody@example.test")
        self.company(self.chief)
        signed_in(self.engine, self.chief)
        self.assertTrue(platform_admin.designate(self.engine, self.chief.email, revoke=True))
        with self.assertRaises(ValueError):
            platform_admin.designate(self.engine, guest.email, revoke=True)
        self.assertEqual(self.code(self.platform("companies")), (403, "IDENTITY_DENIED"))
        self.assertIn("platform.administrator.designated", [i["event"] for i in self.platform("audit", guest).json()["data"]["items"]])

    def test_old_records_are_forgotten_and_evidence_stays(self):
        old = datetime.now(UTC) - timedelta(days=400)
        with self.factory.begin() as db:
            for event in ("company.updated", "tenant.purged", "crm.contact.created"):
                db.add(SystemEvent(event_type=event, auth_tenant_id=4242, payload={}, created_at=old))
        AccountTests.write(self, "vieja@example.test")
        with self.factory.begin() as db:
            db.scalar(select(LandingMessage).where(LandingMessage.email == "vieja@example.test")).created_at = old
        with self.factory.begin() as db:
            self.assertEqual(platform_admin.forget_old_records(db, self.settings), {"contact": 1, "audit": 1})
        self.assertEqual({event for event, _ in self.events(4242)}, {"tenant.purged", "crm.contact.created"})


class DemoTests(PlatformCase):
    def test_a_company_of_the_demo_is_born_with_content(self):
        self.settings.tenant_lifecycle_demo = True
        person = someone()
        body = {"issuer": person.issuer, "subject": person.subject, "issued_at": person.issued_at, "email": person.email, "company": {"name": "Demo"}}
        with patch.object(tenant_lifecycle, "submit", wraps=tenant_lifecycle.submit) as submit:
            made = [self.client().post("/internal/identity/v1/companies", json=body, headers={"X-Internal-Token": "synthetic-bff"}).json()["data"] for _ in range(2)]
        self.assertEqual([m["created"] for m in made], [True, False])
        self.assertEqual(submit.call_count, 1)


class AuthIsOverTests(unittest.TestCase):
    def test_a_token_of_auth_is_not_valid_without_its_key(self):
        settings = Settings(_env_file=None, jwt_public_key="", jwt_public_key_path="")
        settings.external_identity_enabled = True
        app.dependency_overrides = {get_settings: lambda: settings}
        self.addCleanup(app.dependency_overrides.clear)
        token = base64.urlsafe_b64encode(b"{}").decode()
        found = TestClient(app).get("/api/v1/leads", headers={"Authorization": f"Bearer {token}.{token}.x"})
        self.assertEqual(found.status_code, 401)

    def test_nothing_new_depends_on_auth(self):
        root = Path(__file__).resolve().parents[1] / "app"
        for name in ("services/account.py", "services/platform_admin.py", "services/product_media.py", "api/v1/me.py", "api/v1/contact.py"):
            self.assertNotIn('internal_caller("auth")', (root / name).read_text(encoding="utf8"))


if __name__ == "__main__":
    unittest.main()
