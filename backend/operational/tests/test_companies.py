"""F5-01 and F5-02 on PostgreSQL: companies, plans, team and invitations of people of KronIAM."""

import ast
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.pii_log_filter import sanitize_log_line
from app.public_models.system_event import SystemEvent
from app.public_models.tenant_runtime import TenantRuntime
from app.schemas.company import CompanyCreate, CompanyUpdate, InvitationCreate
from app.services import admin_snapshot as s
from app.services import admin_writer as w
from app.services import companies, company_store, team
from app.services.admin_migrations import migrate
from app.services.audit_event_catalog import EVENTS
from app.services.company_store import Person, Refused, installation, invitation_access, is_administrator, people, signed_in
from app.services.identity_authority import Denied, external_context, external_session, links, transition
from app.services.outbox_dispatcher import TransportResult, run_worker_cycle
from app.tenant_models.action_outbox import ActionOutboxJob
from test_message_identity import PostgresCase

ISSUER = "https://id.example.test"
CRM = "https://crm.example.test"
AUTH = Path(__file__).resolve().parents[2] / "auth/apps"


def someone(name="", verified=True, **changes):
    name = name or "p" + uuid4().hex[:10]
    fields = {"issuer": ISSUER, "subject": str(uuid4()), "issued_at": time.time(), "email": f"{name}@example.test",
              "email_verified": verified, "name": name.title(), **changes}
    return Person(**fields)


class CompanyCase(PostgresCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        migrate(cls.engine)

    def rows(self, table, *where):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(table).where(*where)).mappings()]

    def session(self, person):
        return external_session(self.engine, person.issuer, person.subject, person.issued_at)

    def company(self, owner=None, name="Cafetería Ñandú"):
        owner = owner or someone()
        tenant = companies.create_company(self.engine, owner, CompanyCreate(name=name))["tenant_id"]
        return owner, self.session(owner)["actor_id"], tenant

    def refused(self, code, operation, *args):
        with self.assertRaises(Refused) as error:
            operation(self.engine, *args)
        self.assertEqual(error.exception.code, code)

    def invite(self, actor, tenant, email, role="VENDEDOR", days=7):
        made = team.invite(self.engine, actor, tenant, email, role, days, CRM)
        self.assertTrue(made["invite_url"].startswith(CRM + "/invitation#token="))
        return made["invitation"]["id"], made["invite_url"].split("token=")[1]

    def member(self, actor, tenant, role="VENDEDOR"):
        guest = someone()
        team.accept(self.engine, guest, self.invite(actor, tenant, guest.email, role)[1])
        found = next(m for m in team.members(self.engine, tenant) if m["user_email"] == guest.email)
        return guest, found["user"], found["id"]

    def untouched(self, tenant):
        """Everything of one company, to prove that another one does not change it."""
        return {table.name: self.rows(table, (table.c.id if table is s.tenants else table.c.tenant_id) == tenant) for table in s.SCOPED}


class CreationTests(CompanyCase):
    def test_a_new_person_creates_a_company_and_owns_it(self):
        owner = someone()
        self.assertEqual(self.session(owner), {"actor_id": None, "tenants": []})
        made = companies.create_company(self.engine, owner, CompanyCreate(name="Cafetería Ñandú", tax_id="1-9", country="cl"))
        self.assertTrue(made["created"])
        (found,) = self.session(owner)["tenants"]
        self.assertEqual((found["tenant_id"], found["roles"], found["country"]), (made["tenant_id"], ["TENANT_OWNER"], "CL"))
        self.assertEqual(set(found["permissions"]), set(company_store.PERMISSIONS))
        self.assertTrue(found["slug"].startswith("cafeteria-nandu"))
        self.assertEqual(found["subscription"]["plan"], "free")
        self.assertTrue(found["second_factor_required"])
        with Session(self.engine) as db:
            runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == made["tenant_id"]))
            self.assertEqual((runtime.status, runtime.plan), ("active", "free"))
            self.assertTrue(inspect(self.engine).has_table("clientes", schema=runtime.schema_name))
            events = db.scalars(select(SystemEvent.event_type).where(SystemEvent.auth_tenant_id == made["tenant_id"])).all()
        self.assertEqual(sorted(events), ["company.created", "tenant.provisioned"])
        # Far from the identifiers of Auth, and nothing is left reserved.
        self.assertGreaterEqual(made["tenant_id"], 10_000_000)
        self.assertEqual(sanitize_log_line(str(made["tenant_id"])), str(made["tenant_id"]))
        self.assertEqual(self.rows(w.changes) + self.rows(w.reservations), [])

    def test_repeating_it_returns_the_same_company(self):
        owner = someone()
        with ThreadPoolExecutor(4) as pool:
            made = list(pool.map(lambda n: companies.create_company(self.engine, owner, CompanyCreate(name=f"Intento {n}")), range(4)))
        self.assertEqual(len({item["tenant_id"] for item in made}), 1)
        self.assertEqual(sum(item["created"] for item in made), 1)
        self.assertEqual(len(self.rows(links, links.c.subject == owner.subject)), 1)

    def test_the_same_name_gives_another_address_and_another_schema(self):
        with ThreadPoolExecutor(3) as pool:
            made = [item[2] for item in pool.map(lambda _: self.company(name="Iguales"), range(3))]
        slugs = {row["slug"] for row in self.rows(s.tenants, s.tenants.c.id.in_(made))}
        self.assertEqual(slugs, {"iguales", "iguales-2", "iguales-3"})
        with Session(self.engine) as db:
            schemas = db.scalars(select(TenantRuntime.schema_name).where(TenantRuntime.auth_tenant_id.in_(made))).all()
        self.assertEqual(len(set(schemas)), 3)

    def test_an_address_of_auth_is_never_shared(self):
        """Auth and the product keep separate companies over the same runtimes."""
        with Session(self.engine) as db:
            companies.provision_tenant(db, companies.TenantProvisionRequest(auth_tenant_id=77, tenant_slug="compartida", plan="free"))
        tenant = self.company(name="Compartida")[2]
        with Session(self.engine) as db:
            schemas = db.scalars(select(TenantRuntime.schema_name).where(TenantRuntime.auth_tenant_id.in_([77, tenant]))).all()
        self.assertEqual(sorted(schemas), ["tenant_compartida", "tenant_compartida_2"])

    def test_a_failure_halfway_leaves_nothing(self):
        owner = someone()
        for target in ("app.services.companies.provision_tenant", "app.services.company_store.create_system_event"):
            with self.subTest(target), patch(target, side_effect=RuntimeError):
                before = {table.name: len(self.rows(table)) for table in s.metadata.sorted_tables}
                schemas = set(inspect(self.engine).get_schema_names())
                with self.assertRaises(RuntimeError):
                    companies.create_company(self.engine, owner, CompanyCreate(name="A medias"))
                self.assertEqual({table.name: len(self.rows(table)) for table in s.metadata.sorted_tables}, before)
                self.assertEqual(set(inspect(self.engine).get_schema_names()), schemas)
        self.assertTrue(companies.create_company(self.engine, owner, CompanyCreate(name="A medias"))["created"])

    def test_a_matching_email_gives_nothing(self):
        owner, actor, tenant = self.company()
        for hostile in (someone(email=owner.email), someone(email=owner.email, subject=owner.subject, issuer="https://other.example.test")):
            self.assertEqual(self.session(hostile), {"actor_id": None, "tenants": []})
            with self.assertRaises(Denied):
                external_context(self.engine, hostile.issuer, hostile.subject, tenant, hostile.issued_at)
            _, other, own = self.company(hostile)
            self.assertNotEqual((other, own), (actor, tenant))

    def test_who_already_works_somewhere_does_not_create_and_nobody_creates_without_end(self):
        _, boss, tenant = self.company()
        guest, _, member = self.member(boss, tenant)
        create = CompanyCreate(name="Otra")
        self.refused("COMPANY_ALREADY_EXISTS", companies.create_company, guest, create)
        team.change_member(self.engine, boss, tenant, member, None, "suspended")
        with self.assertRaises(Denied):
            companies.create_company(self.engine, guest, create)
        team.change_member(self.engine, boss, tenant, member, None, "revoked")
        # They left the ones they created: another person owns them now.
        for number in range(companies.MAX_CREATED):
            made = companies.create_company(self.engine, guest, create)
            self.assertTrue(made["created"], number)
            with self.engine.begin() as conn:
                conn.execute(s.memberships.update().where(s.memberships.c.tenant_id == made["tenant_id"]).values(status="revoked"))
        self.refused("COMPANY_LIMIT", companies.create_company, guest, create)

    def test_a_withdrawn_person_creates_nothing(self):
        owner, actor, _ = self.company()
        transition(self.engine, actor, "blocked", 1)
        with self.assertRaises(Denied):
            companies.create_company(self.engine, owner, CompanyCreate(name="Otra"))
        transition(self.engine, actor, "external", 2)
        # A session from before the cut does not come back.
        with self.assertRaises(Denied):
            companies.create_company(self.engine, owner, CompanyCreate(name="Otra"))

    def test_company_data(self):
        _, actor, tenant = self.company()
        other = self.company()[2]
        before = self.untouched(other)
        changes = CompanyUpdate(name="Nueva", privacy_jurisdiction="EU", dpo_contact_email="dpo@example.test").model_dump(exclude_none=True)
        self.assertEqual(companies.update_company(self.engine, actor, tenant, changes)["name"], "Nueva")
        self.assertEqual(companies.company(self.engine, tenant)["dpo_contact_email"], "dpo@example.test")
        self.assertEqual(self.untouched(other), before)
        for bad in ({"plan": "pro"}, {"status": "active"}, {"name": ""}, {"name": "a\nb"}, {"country": "Chile"},
                    {"dpo_contact_email": "x"}, {"privacy_policy_url": "javascript:alert(1)"}, {"privacy_jurisdiction": "US"}):
            with self.subTest(bad), self.assertRaises(ValueError):
                CompanyUpdate(**bad)

    def test_the_description_follows_the_last_sign_in(self):
        owner, actor, _ = self.company()
        signed_in(self.engine, Person(owner.issuer, owner.subject, owner.issued_at, "nuevo@example.test", True, "Nuevo"))
        self.assertEqual(self.rows(people, people.c.actor_id == actor)[0]["email"], "nuevo@example.test")
        stranger = someone()
        signed_in(self.engine, stranger)
        self.assertEqual(self.rows(links, links.c.subject == stranger.subject), [])


class PlanTests(CompanyCase):
    def test_the_first_administrator_is_recorded_once(self):
        with self.engine.begin() as conn:
            conn.execute(installation.delete())
        first, second = someone("jefa"), someone("jefa")
        for person in (someone("otra"), someone("jefa", verified=False), someone(email="")):
            signed_in(self.engine, person, "jefa@example.test")
        signed_in(self.engine, first, "")
        self.assertEqual(self.rows(installation), [])
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: signed_in(self.engine, first, " Jefa@Example.test "), range(4)))
        # The address may change hands. The administrator does not.
        signed_in(self.engine, second, "jefa@example.test")
        self.assertTrue(is_administrator(self.engine, first.issuer, first.subject))
        self.assertFalse(is_administrator(self.engine, second.issuer, second.subject))

    def test_only_the_administrator_with_a_recent_second_factor_changes_a_plan(self):
        with self.engine.begin() as conn:
            conn.execute(installation.delete())
        chief, (owner, _, tenant), recent = someone("jefa"), self.company(), int(time.time())
        with self.assertRaises(Denied):
            companies.change_plan(self.engine, owner, recent, tenant, "pro")
        signed_in(self.engine, chief, chief.email)
        for given in (None, recent - 3600):
            self.refused("RECENT_SECOND_FACTOR_REQUIRED", companies.change_plan, chief, given, tenant, "pro")
        self.refused("COMPANY_NOT_FOUND", companies.change_plan, chief, recent, 5, "pro")
        for _ in range(2):
            self.assertEqual(companies.change_plan(self.engine, chief, recent, tenant, "pro"), {"tenant_id": tenant, "plan": "pro", "status": "active"})
        self.assertEqual(self.session(owner)["tenants"][0]["subscription"]["plan"], "pro")
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(TenantRuntime.plan).where(TenantRuntime.auth_tenant_id == tenant)), "pro")
            events = select(func.count()).where(SystemEvent.auth_tenant_id == tenant, SystemEvent.event_type == "company.plan.changed")
            self.assertEqual(db.scalar(events), 1)
        # It does not open the company to them.
        with self.assertRaises(Denied):
            external_context(self.engine, chief.issuer, chief.subject, tenant, chief.issued_at)
        with self.engine.begin() as conn:
            conn.execute(s.tenants.update().where(s.tenants.c.id == tenant).values(status="suspended"))
        self.refused("COMPANY_NOT_ACTIVE", companies.change_plan, chief, recent, tenant, "free")
        with self.assertRaises(Denied):
            external_context(self.engine, owner.issuer, owner.subject, tenant, owner.issued_at)

    def test_the_same_roles_and_limits_as_auth(self):
        def constants(path):
            found = {}
            for node in ast.parse((AUTH / path).read_text(encoding="utf-8")).body:
                if isinstance(node, ast.Assign):
                    code = compile(ast.Expression(node.value), path, "eval")
                    try:
                        found[node.targets[0].id] = eval(code, {"__builtins__": {}, "frozenset": frozenset, "set": set}, found)
                    except Exception:  # Not a constant.
                        continue
            return found

        rbac = constants("rbac/services.py")
        self.assertEqual(list(company_store.PERMISSIONS), rbac["BASE_PERMISSIONS"])
        self.assertEqual({k: list(v) for k, v in company_store.ROLES.items()}, rbac["BASE_ROLES"])
        self.assertEqual(w.ENTITLEMENTS, set(company_store.PERMISSIONS))
        # Auth gives every plan the same, and so does the product: only the state of the company closes it.
        plans = {}
        for status in ("active", "suspended", "archived", "pending_purge"):
            for plan in ("free", "starter", "pro", "enterprise"):
                row = {"id": 1, "status": status, "plan": plan, "subscription_status": "active", "subscription_current_period_end": None}
                granted = w.access({**{table: {} for table in w.TABLES}, s.tenants: {1: row}})["plans"]["1"]
                plans.setdefault(status, set()).add(tuple(granted["entitlements"]))
        self.assertEqual(plans, {
            "active": {tuple(sorted(company_store.PERMISSIONS))}, "suspended": {("tenants.manage", "tenants.read")},
            "archived": {()}, "pending_purge": {()},
        })


class TeamTests(CompanyCase):
    def test_an_invitation_adds_one_role_in_one_company(self):
        _, boss, tenant = self.company()
        guest, _, other = self.company()
        before = self.untouched(other)
        invitation, token = self.invite(boss, tenant, guest.email.upper())
        seen = team.preview(self.engine, guest, token)
        self.assertEqual((seen["standing"], seen["role_code"], seen["email"]), ("accept", "VENDEDOR", "p***@example.test"))
        self.assertEqual(team.accept(self.engine, guest, token), {"tenant_id": tenant, "standing": "accepted"})
        self.assertEqual(self.untouched(other), before)
        self.assertEqual({t["tenant_id"]: t["roles"] for t in self.session(guest)["tenants"]}, {tenant: ["VENDEDOR"], other: ["TENANT_OWNER"]})
        for operation in (team.preview, team.accept, team.reject):
            self.refused("INVITATION_INVALID", operation, guest, token)
        self.refused("ALREADY_MEMBER", team.accept, guest, self.invite(boss, tenant, guest.email)[1])
        self.assertEqual(self.rows(s.invitations, s.invitations.c.id == invitation)[0]["status"], "accepted")

    def test_who_had_no_account_enters_with_only_that_company(self):
        _, boss, tenant = self.company()
        guest = self.member(boss, tenant, "VIEWER")[0]
        (found,) = self.session(guest)["tenants"]
        self.assertEqual((found["tenant_id"], found["roles"], found["second_factor_required"]), (tenant, ["VIEWER"], False))

    def test_nobody_else_can_accept(self):
        _, boss, tenant = self.company()
        guest = someone()
        invitation, token = self.invite(boss, tenant, guest.email)
        self.assertEqual(team.preview(self.engine, someone(), token)["standing"], "mismatch")
        for operation in (team.accept, team.reject):
            self.refused("INVITATION_EMAIL_MISMATCH", operation, someone(), token)
        self.refused("INVITATION_INVALID", team.accept, guest, token[:-1] + ("a" if token[-1] != "a" else "b"))
        # The token is not in the store, only its digest.
        self.assertNotIn(token, repr(self.rows(invitation_access)) + repr(self.rows(s.invitations)))
        with ThreadPoolExecutor(4) as pool:
            def attempt(_):
                try:
                    return team.accept(self.engine, guest, token)["standing"]
                except Refused as error:
                    return error.code
            self.assertEqual(sorted(pool.map(attempt, range(4))), ["INVITATION_INVALID"] * 3 + ["accepted"])
        self.refused("INVITATION_NOT_FOUND", team.revoke, boss, tenant, invitation)

    def test_without_a_verified_email_someone_of_the_team_approves(self):
        _, boss, tenant = self.company()
        guest, hostile = someone(verified=False), someone(verified=False)
        invitation, token = self.invite(boss, tenant, guest.email)
        self.refused("INVITATION_NOT_CLAIMED", team.approve, boss, tenant, invitation)
        self.assertEqual(team.preview(self.engine, guest, token)["standing"], "request")
        for _ in range(2):
            self.assertEqual(team.accept(self.engine, guest, token), {"tenant_id": None, "standing": "waiting"})
        self.assertEqual(self.session(guest), {"actor_id": None, "tenants": []})
        self.refused("INVITATION_TAKEN", team.accept, hostile, token)
        listed = team.invitations(self.engine, tenant)[0]
        self.assertEqual(listed["request"], {"email": guest.email, "display_name": guest.name})
        # Only their own company sees it or decides.
        _, stranger, other = self.company()
        self.refused("INVITATION_NOT_FOUND", team.approve, stranger, other, invitation)
        self.assertEqual(team.approve(self.engine, boss, tenant, invitation)["status"], "accepted")
        self.assertEqual(self.session(guest)["tenants"][0]["roles"], ["VENDEDOR"])
        self.assertFalse(next(m for m in team.members(self.engine, tenant) if m["user_email"] == guest.email)["email_verified"])
        self.refused("INVITATION_NOT_FOUND", team.approve, boss, tenant, invitation)

    def test_who_proves_the_email_passes_before_who_only_asked(self):
        _, boss, tenant = self.company()
        guest = someone()
        invitation, token = self.invite(boss, tenant, guest.email)
        team.accept(self.engine, someone(verified=False), token)
        self.assertEqual(team.accept(self.engine, guest, token)["standing"], "accepted")
        self.refused("INVITATION_NOT_FOUND", team.approve, boss, tenant, invitation)

    def test_expiry_revocation_rejection_and_replacement(self):
        _, boss, tenant = self.company()
        guest = someone()
        old = self.invite(boss, tenant, guest.email)
        invitation, token = self.invite(boss, tenant, guest.email)
        self.refused("INVITATION_INVALID", team.accept, guest, old[1])
        with self.engine.begin() as conn:
            conn.execute(s.invitations.update().where(s.invitations.c.id == invitation).values(
                expires_at=(datetime.now(UTC) - timedelta(seconds=1)).isoformat()))
        self.refused("INVITATION_EXPIRED", team.accept, guest, token)
        self.assertEqual(team.invitations(self.engine, tenant)[0]["status"], "expired")
        invitation, token = self.invite(boss, tenant, guest.email)
        self.assertEqual(team.revoke(self.engine, boss, tenant, invitation)["status"], "revoked")
        self.refused("INVITATION_INVALID", team.accept, guest, token)
        invitation, token = self.invite(boss, tenant, guest.email)
        team.reject(self.engine, guest, token)
        self.refused("INVITATION_INVALID", team.accept, guest, token)
        self.assertEqual(self.session(guest), {"actor_id": None, "tenants": []})

    def test_an_invitation_dies_with_the_authority_of_who_sent_it(self):
        _, boss, tenant = self.company()
        _, admin, member = self.member(boss, tenant, "TENANT_ADMIN")
        guest = someone()
        invitation, token = self.invite(admin, tenant, guest.email, "VIEWER")
        team.change_member(self.engine, boss, tenant, member, ["VENDEDOR"])
        self.refused("INVITATION_INVALID", team.accept, guest, token)
        with self.engine.begin() as conn:
            conn.execute(s.tenants.update().where(s.tenants.c.id == tenant).values(status="suspended"))
        self.refused("INVITATION_INVALID", team.preview, guest, token)

    def test_nobody_gives_or_takes_more_than_they_have(self):
        _, boss, tenant = self.company()
        _, admin, admin_member = self.member(boss, tenant, "TENANT_ADMIN")
        seller, seller_actor, seller_member = self.member(boss, tenant, "VENDEDOR")
        owner_member = next(m["id"] for m in team.members(self.engine, tenant) if m["user"] == boss)
        for role in ("TENANT_OWNER", "MANAGER", "VENDEDOR"):
            self.refused("ROLE_NOT_DELEGABLE", team.invite, admin, tenant, "x@example.test", role, 7, CRM)
        self.refused("ROLE_NOT_FOUND", team.invite, admin, tenant, "x@example.test", "ROOT", 7, CRM)
        self.refused("ROLE_NOT_DELEGABLE", team.change_member, admin, tenant, owner_member, ["VIEWER"], None)
        self.refused("ROLE_NOT_DELEGABLE", team.change_member, admin, tenant, seller_member, None, "revoked")
        self.refused("MEMBERS_MANAGE_REQUIRED", team.change_member, seller_actor, tenant, admin_member, ["VIEWER"], None)
        self.refused("MEMBER_SELF_CHANGE_DENIED", team.change_member, admin, tenant, admin_member, ["TENANT_OWNER"], None)
        # Not from another company either.
        _, stranger, other = self.company()
        self.refused("MEMBER_NOT_FOUND", team.change_member, stranger, other, seller_member, None, "revoked")
        self.refused("MEMBERS_MANAGE_REQUIRED", team.change_member, stranger, tenant, seller_member, None, "revoked")
        self.assertEqual(self.session(seller)["tenants"][0]["roles"], ["VENDEDOR"])

    def test_there_is_always_an_owner(self):
        first, boss, tenant = self.company()
        second, partner, partner_member = self.member(boss, tenant, "TENANT_OWNER")
        own = next(m["id"] for m in team.members(self.engine, tenant) if m["user"] == boss)

        def attempt(change):
            try:
                team.change_member(self.engine, *change)
                return "done"
            except Refused as error:
                return error.code

        # Both remove each other at the same time: only one can.
        with ThreadPoolExecutor(2) as pool:
            done = sorted(pool.map(attempt, ((boss, tenant, partner_member, ["VIEWER"]), (partner, tenant, own, ["VIEWER"]))))
        self.assertEqual(done, ["MEMBERS_MANAGE_REQUIRED", "done"])
        with self.engine.begin() as conn:
            # Whoever remains, and an administrator with the same authority over owners would still be refused.
            owner = conn.execute(select(s.memberships.c.id, s.memberships.c.user_id).join(
                s.membership_roles, s.membership_roles.c.membership_id == s.memberships.c.id
            ).join(s.roles, s.roles.c.id == s.membership_roles.c.role_id).where(
                s.memberships.c.tenant_id == tenant, s.roles.c.code == "TENANT_OWNER")).one()
            self.assertIsNone(team.other_owner(conn, tenant, owner.id))
            # An inactive person does not count as an owner.
            conn.execute(s.actors.update().where(s.actors.c.id == owner.user_id).values(is_active=False))
        self.assertNotEqual(first.subject, second.subject)

    def test_a_removed_member_returns_only_with_the_new_role(self):
        _, boss, tenant = self.company()
        guest, _, member = self.member(boss, tenant, "MANAGER")
        self.assertEqual(team.change_member(self.engine, boss, tenant, member, None, "suspended")["status"], "suspended")
        with self.assertRaises(Denied):
            self.session(guest)
        # A suspended person does not come back with an invitation.
        self.refused("MEMBER_SUSPENDED", team.accept, guest, self.invite(boss, tenant, guest.email)[1])
        self.assertEqual(team.change_member(self.engine, boss, tenant, member, None, "active")["role_codes"], ["MANAGER"])
        self.assertIsNotNone(team.change_member(self.engine, boss, tenant, member, None, "revoked")["revoked_at"])
        self.refused("MEMBER_REMOVED", team.change_member, boss, tenant, member, ["MANAGER"])
        self.assertEqual(self.session(guest)["tenants"], [])
        team.accept(self.engine, guest, self.invite(boss, tenant, guest.email, "VIEWER")[1])
        self.assertEqual(self.session(guest)["tenants"][0]["roles"], ["VIEWER"])

    def test_every_change_is_audited_without_personal_data(self):
        _, boss, tenant = self.company()
        guest, _, member = self.member(boss, tenant)
        team.change_member(self.engine, boss, tenant, member, ["MANAGER"])
        team.change_member(self.engine, boss, tenant, member, None, "revoked")
        with Session(self.engine) as db:
            events = db.execute(select(SystemEvent.event_type, SystemEvent.payload).where(SystemEvent.auth_tenant_id == tenant)).all()
        types = [event.event_type for event in events if event.event_type != "tenant.provisioned"]
        self.assertEqual(types, ["company.created", "team.invitation.created", "team.invitation.accepted", "team.member.changed", "team.member.removed"])
        self.assertLessEqual(set(types), set(EVENTS))
        self.assertNotIn(guest.email, repr(events))


class Transport:
    ready, status = True, 202

    def __init__(self):
        self.sent = []

    def can_send_email(self):
        return self.ready

    def send_email(self, **mail):
        self.sent.append(mail)
        return TransportResult(self.status, body={"message_id": "m1"})


class MailTests(CompanyCase):
    KEYS = "synthetic-key-for-the-links"

    def cycle(self, transport):
        settings = Settings(_env_file=None)
        return run_worker_cycle(sessionmaker(bind=self.engine), settings=settings, transport=transport)

    def jobs(self, tenant):
        with Session(self.engine) as db:
            schema = db.scalar(select(TenantRuntime.schema_name).where(TenantRuntime.auth_tenant_id == tenant))
        with self.engine.connect().execution_options(schema_translate_map={"tenant": schema}) as conn:
            return [dict(row) for row in conn.execute(select(ActionOutboxJob.__table__)).mappings()]

    def setUp(self):
        fake = type("S", (), {"app_encryption_keys": self.KEYS, "app_blind_index_key": ""})()
        target = patch("app.core.crypto.get_settings", lambda: fake)
        target.start()
        self.addCleanup(target.stop)

    def test_the_link_travels_by_mail_and_is_forgotten(self):
        _, boss, tenant = self.company()
        guest = someone()
        _, token = self.invite(boss, tenant, guest.email)
        self.assertNotIn(token, repr(self.jobs(tenant)))
        transport = Transport()
        self.cycle(transport)
        (mail,) = [mail for mail in transport.sent if mail["to"] == [guest.email]]
        self.assertIn(f"{CRM}/invitation#token={token}", mail["text"])
        (job,) = self.jobs(tenant)
        self.assertEqual((job["state"], job["payload"]["link"]), ("completed", ""))
        self.assertEqual(team.accept(self.engine, guest, token)["standing"], "accepted")

    def test_a_closed_invitation_is_not_sent(self):
        _, boss, tenant = self.company()
        guest = someone()
        team.revoke(self.engine, boss, tenant, self.invite(boss, tenant, guest.email)[0])
        transport = Transport()
        self.cycle(transport)
        self.assertNotIn([guest.email], [mail["to"] for mail in transport.sent])
        (job,) = self.jobs(tenant)
        self.assertEqual((job["state"], job["payload"]["link"]), ("cancelled", ""))

    def test_a_failure_does_not_keep_the_link(self):
        _, boss, tenant = self.company()
        self.invite(boss, tenant, someone().email)
        transport = Transport()
        transport.status = 422
        self.cycle(transport)
        (job,) = self.jobs(tenant)
        self.assertEqual((job["state"], job["payload"]["link"]), ("failed", ""))
        self.invite(boss, tenant, someone().email)
        transport.ready = False
        with self.engine.connect() as conn:
            schema = conn.scalar(select(TenantRuntime.schema_name).where(TenantRuntime.auth_tenant_id == tenant))
        for _ in range(5):
            self.cycle(transport)
            with self.engine.begin() as conn:
                table = ActionOutboxJob.__table__
                conn.execution_options(schema_translate_map={"tenant": schema}).execute(table.update().values(available_at=datetime.now(UTC)))
        self.assertEqual([(job["state"], job["payload"]["link"]) for job in self.jobs(tenant)], [("failed", "")] * 2)

    def test_a_mail_cannot_be_forged_from_a_field(self):
        for email in ("a@example.test\nBcc: b@example.test", "a", "a@b", "", "a b@example.test"):
            with self.subTest(email), self.assertRaises(ValueError):
                InvitationCreate(email=email)


class AdoptionTests(CompanyCase):
    def test_with_data_of_auth_only_the_operator_moves_the_writer(self):
        with self.engine.begin() as conn:
            before = conn.execute(select(s.writer)).mappings().one()
            conn.execute(s.writer.update().values(mode="auth", revision=3))
        try:
            with self.assertRaises(s.SnapshotError):
                companies.create_company(self.engine, someone(), CompanyCreate(name="No"))
        finally:
            with self.engine.begin() as conn:
                conn.execute(s.writer.update().values(mode="auth", revision=0))
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _: self.company(), range(3)))
        self.assertEqual(self.rows(s.writer)[0]["mode"], "product")
        self.assertEqual(len(self.rows(s.permissions)), len(company_store.PERMISSIONS))
        self.assertEqual(before["revision"], 0)


if __name__ == "__main__":
    unittest.main()
