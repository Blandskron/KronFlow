"""Source-side adapter for an authorized, isolated Django snapshot. No target connection."""

import json
import os
from datetime import datetime

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction

FIELDS = {
    "tenants": (
        "tenants.Tenant",
        (
            "slug name legal_name tax_id logo_url country privacy_jurisdiction dpo_contact_email "
            "privacy_policy_url status plan subscription_status subscription_provider "
            "subscription_external_id subscription_current_period_end pending_purge_at purge_after "
            "created_by_id created_at updated_at"
        ),
    ),
    "memberships": (
        "tenants.TenantMembership",
        "tenant_id user_id status invited_by_id joined_at revoked_at created_at updated_at",
    ),
    "invitations": (
        "tenants.TenantInvitation",
        (
            "tenant_id email role_code status invited_by_id accepted_by_id expires_at "
            "accepted_at rejected_at revoked_at created_at"
        ),
    ),
    "permissions": ("rbac.Permission", "code resource action description created_at"),
    "roles": (
        "rbac.TenantRole",
        "tenant_id code name description is_system created_at updated_at",
    ),
    "role_permissions": (
        "rbac.RolePermission",
        "role__tenant_id role_id permission_id created_at",
    ),
    "membership_roles": (
        "rbac.MembershipRole",
        "membership__tenant_id membership_id role_id created_at",
    ),
}


def encode(value):
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError("unexpected export field")


def export_admin(path):
    if settings.SIMPLE_JWT["ISSUER"] != "kronflow-auth":
        raise ValueError("v1 requires the canonical Auth issuer")
    with transaction.atomic(durable=True):
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                )
        doc = {
            "version": "kronflow-admin/v1",
            "actors": [
                {
                    "id": pk,
                    "issuer": "kronflow-auth",
                    "subject": str(pk),
                    "is_active": active,
                }
                for pk, active in get_user_model()
                .objects.order_by("pk")
                .values_list("pk", "is_active")
            ],
        }
        for section, (model, fields) in FIELDS.items():
            records = (
                apps.get_model(model)
                .objects.order_by("pk")
                .values("id", *fields.split())
            )
            doc[section] = [
                {k.split("__")[-1]: v for k, v in row.items()} for row in records
            ]
    payload = json.dumps(doc, default=encode, sort_keys=True).encode()
    with os.fdopen(
        os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        ),
        "wb",
    ) as output:
        output.write(payload)
