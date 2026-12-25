"""What the product writes by itself in the administrative schema: people, companies and access.

`admin_writer` moves and mirrors the rows of Auth. This module adds the ones that are born here, for
people of KronIAM, in one transaction each: nothing stays half done.
"""

import hashlib
import logging
import re
import secrets
import time
import unicodedata
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import BigInteger, Boolean, Column, Float, ForeignKey, Integer, Sequence, String, Table, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.public_models.product_media import ProductMedia
from app.public_models.tenant_runtime import TenantRuntime
from app.services import admin_snapshot as s
from app.services import admin_writer as w
from app.services.identity_authority import Denied, external_session, links
from app.services.tenant_provisioning_service import create_system_event

logger = logging.getLogger(__name__)
# What a person says of themselves through KronIAM. It is shown and never identifies anybody: `links` does.
people = Table(
    "people", s.metadata,
    Column("actor_id", BigInteger, ForeignKey("actors.id"), primary_key=True, autoincrement=False),
    Column("email", String(254), nullable=False),
    Column("email_verified", Boolean, nullable=False),
    Column("display_name", String(150), nullable=False),
)
invitation_access = Table(
    "invitation_access", s.metadata,
    Column("invitation_id", BigInteger, ForeignKey("invitations.id"), primary_key=True, autoincrement=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    # Who asked to enter without a verified email. They wait for someone who manages the team.
    Column("issuer", String(255)),
    Column("subject", String(255)),
    Column("email", String(254)),
    Column("display_name", String(150)),
    Column("claimed_at", Float),
)
# Who administers this installation. The first one, by their verified email; any other, from the server.
installation = Table(
    "installation", s.metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("issuer", String(255), nullable=False),
    Column("subject", String(255), nullable=False),
    Column("claimed_at", Float, nullable=False),
)
# Far from the identifiers of Auth, which count from 1. Eight digits: the logs hide longer numbers as phones.
new_ids = Sequence("new_ids", start=10_000_000, maxvalue=99_999_999, metadata=s.metadata)

# The same roles and permissions as Auth. A test compares them.
PERMISSIONS = (
    "users.read", "users.create", "roles.assign", "agents.create", "whatsapp.connect", "crm.manage", "audit.read",
    "auth.verify_token", "sessions.validate", "tenants.read", "tenants.manage", "members.manage", "signing_keys.rotate",
)
ROLES = {
    "TENANT_OWNER": PERMISSIONS,
    "TENANT_ADMIN": ("users.read", "users.create", "roles.assign", "audit.read", "tenants.read", "members.manage"),
    "MANAGER": ("users.read", "agents.create", "crm.manage"),
    "VENDEDOR": ("users.read", "crm.manage", "whatsapp.connect"),
    "AGENT_SUPERVISOR": ("users.read", "agents.create"),
    "AGENT_OPERATOR": ("agents.create", "whatsapp.connect"),
    "VIEWER": ("users.read",),
}


class Refused(Exception):
    """An answer for the person, not a failure."""

    def __init__(self, status, code, message):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class Person:
    """Who KronIAM says is asking. `email` is only proof of anything when it is verified."""

    issuer: str
    subject: str
    issued_at: float
    email: str = ""
    email_verified: bool = False
    name: str = ""

    @property
    def scope(self):
        return "p:" + hashlib.sha256(f"{self.issuer}\n{self.subject}".encode()).hexdigest()[:30]


def now():
    return datetime.now(UTC).isoformat()


def slugify(value):
    """As Django does, which gave every address until now."""
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", plain)).strip("-_")


class Change:
    """The open transaction. `hold` makes everyone else wait for a company or a person."""

    def __init__(self, conn, change_id):
        self.conn, self.id, self.held = conn, change_id, set()

    def hold(self, *scopes):
        w.reserve(self.conn, self.id, set(scopes) - self.held)
        self.held |= set(scopes)

    def new_id(self):
        return self.conn.scalar(new_ids)

    def row(self, table, *where):
        found = self.conn.execute(select(table).where(*where).with_for_update()).mappings().one_or_none()
        return dict(found) if found else None

    def add(self, *rows):
        """Rows are (table, fields). Returns their identifiers."""
        edits = {(table, fields["id"]): (None, fields) for table, fields in rows}
        w.write(self.conn, edits)

    def set(self, table, row, **fields):
        if "updated_at" in table.c:
            fields["updated_at"] = now()
        w.write(self.conn, {(table, row["id"]): (row, {**row, **fields})})
        return {**row, **fields}

    @contextmanager
    def session(self):
        """For the services of the product, which commit by themselves: here only the end does."""
        with Session(bind=self.conn, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
            yield db
            db.commit()

    def record(self, event, tenant_id, **reference):
        with self.session() as db:
            schema = db.scalar(select(TenantRuntime.schema_name).where(TenantRuntime.auth_tenant_id == tenant_id))
            create_system_event(db, event, tenant_id, schema, reference)


def adopt(conn):
    """The first company of a new installation makes the product the writer of these tables.

    With data of Auth here, only the operator moves the writer (see `admin_writer.dispatch`).
    """
    mode = conn.scalar(select(s.writer.c.mode))
    if mode == "auth":
        state = conn.execute(select(s.writer).with_for_update()).mappings().one()
        if state["mode"] == "auth":
            empty = conn.scalar(select(func.count()).select_from(s.manifest)) == 0
            w.require(empty and state["revision"] == 0)
            conn.execute(s.writer.update().values(mode="product", revision=1))
            stamp = now()
            w.write(conn, {
                (s.permissions, key): (None, {
                    "id": key, "code": code, "resource": code.split(".")[0], "action": code.split(".")[1],
                    "description": "", "created_at": stamp,
                })
                for code in PERMISSIONS for key in [conn.scalar(new_ids)]
            })
    # Shared with other changes, exclusive against a change of writer.
    w.require(conn.scalar(select(s.writer.c.mode).with_for_update(read=True)) == "product")


@contextmanager
def changing(engine, *scopes):
    """One transaction over some companies and people. Always hold people before companies."""
    change_id = secrets.token_hex(16)
    with s.bind(engine).begin() as conn:
        adopt(conn)
        conn.execute(w.changes.insert().values(id=change_id, created_at=time.time(), inverse="[]"))
        change = Change(conn, change_id)
        change.hold(*scopes)
        yield change
        # Nobody sees them: they only make the others wait until this transaction ends.
        conn.execute(w.reservations.delete().where(w.reservations.c.change_id == change_id))
        conn.execute(w.changes.delete().where(w.changes.c.id == change_id))


def find_actor(conn, person):
    """Their actor, or None the first time. Only `(issuer, subject)` finds it, never the email."""
    link = conn.execute(
        select(links).where(links.c.issuer == person.issuer, links.c.subject == person.subject)
    ).mappings().one_or_none()
    if link is None:
        return None
    active = conn.scalar(select(s.actors.c.is_active).where(s.actors.c.id == link["actor_id"]))
    if link["state"] != "external" or person.issued_at <= link["cut_at"] or not active:
        raise Denied
    return link["actor_id"]


def ensure_actor(change, person):
    """With the scope of the person held."""
    actor = find_actor(change.conn, person)
    if actor is None:
        actor = change.new_id()
        change.add((s.actors, {"id": actor, "issuer": "kronflow", "subject": str(actor), "is_active": True}))
        change.conn.execute(links.insert().values(
            actor_id=actor, issuer=person.issuer, subject=person.subject, state="external", generation=1, cut_at=0.0,
        ))
    change.hold(f"a:{actor}")
    describe(change.conn, actor, person)
    return actor


def describe(conn, actor, person):
    fields = {"email": person.email, "email_verified": person.email_verified, "display_name": person.name}
    before = conn.execute(select(people).where(people.c.actor_id == actor)).mappings().one_or_none()
    if before is None:
        conn.execute(people.insert().values(actor_id=actor, **fields))
    elif {key: before[key] for key in fields} != fields:
        conn.execute(people.update().where(people.c.actor_id == actor).values(**fields))


def signed_in(engine, person, administrator=""):
    """Called once per sign-in: refresh what is shown of them and give the installation its administrator."""
    with s.bind(engine).begin() as conn:
        link = select(links.c.actor_id).where(
            links.c.issuer == person.issuer, links.c.subject == person.subject, links.c.state == "external"
        )
        actor = conn.scalar(link)
        if actor is not None:
            describe(conn, actor, person)
        if not administrator or not person.email_verified or person.email.lower() != administrator.strip().lower():
            return
        # Only once, whoever has that address later. The key decides between two at the same time.
        if conn.scalar(select(installation.c.id)) is None:
            with suppress(IntegrityError), conn.begin_nested():
                conn.execute(installation.insert().values(
                    id=1, issuer=person.issuer, subject=person.subject, claimed_at=time.time(),
                ))
                logger.info("installation administrator recorded")


def session_of(engine, person):
    """Who they are and where they may enter, for the session backend."""
    administrator = is_administrator(engine, person.issuer, person.subject)
    try:
        found = external_session(engine, person.issuer, person.subject, person.issued_at)
    except Denied:
        # Whoever administers the installation can always undo a suspension, also that of their own company.
        if not administrator:
            raise
        with s.bind(engine).connect() as conn:
            found = {"actor_id": find_actor(conn, person), "tenants": []}
    picture = select(ProductMedia.id).where(ProductMedia.kind == "avatar", ProductMedia.owner_id == found["actor_id"])
    with Session(engine) as db:
        name = db.scalar(picture) if found["actor_id"] else None
    return {**found, "administrator": administrator, "avatar_url": f"/media/{name}.webp" if name else ""}


def is_administrator(engine, issuer, subject):
    query = select(installation.c.id).where(installation.c.issuer == issuer, installation.c.subject == subject)
    with s.bind(engine).connect() as conn:
        return conn.scalar(query) is not None
