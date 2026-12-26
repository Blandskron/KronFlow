"""The preferences of a person: nobody overwrites what they did not see, and an erasure is final."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app.public_models.product_privacy import ProductAudit, ProductProfile
from app.services import product_profile
from test_message_identity import PostgresCase


class ProfileTests(PostgresCase):
    def change(self, operation, *args):
        with sessionmaker(self.engine).begin() as db:
            operation(db, *args)

    def refused(self, code, *args):
        with self.assertRaises(HTTPException) as error:
            self.change(product_profile.write, *args)
        self.assertEqual(error.exception.status_code, code)

    def test_a_revision_is_written_once_and_an_erasure_is_final(self):
        fields = dict(display_name="Pilot", timezone="UTC", locale="es-CL", phone="")
        self.refused(422, 71, 0, {"phone": "1"})
        self.change(product_profile.write, 71, 0, fields)
        self.refused(409, 71, 0, fields)
        self.refused(422, 71, 1, {"mfa_enabled": "no"})
        self.refused(422, 71, 1, {"phone": 5})
        self.change(product_profile.write, 71, 1, {"phone": "5"})
        with sessionmaker(self.engine).begin() as db:
            found = db.get(ProductProfile, 71)
            self.assertEqual((found.phone, found.timezone, found.revision), ("5", "UTC", 2))
        for _ in range(2):
            self.change(product_profile.erase, 71)
        self.refused(410, 71, 0, fields)

    def test_an_erasure_leaves_the_old_records_without_the_person(self):
        now = datetime.now(UTC)
        with sessionmaker(self.engine).begin() as db:
            for key, person in ((3, 12), (4, 13)):
                db.add(ProductAudit(id=key, tenant_id=7, user_id=person, event="role_changed", created_at=now, details={"role_id": 1}))
        self.change(product_profile.erase, 12)
        with sessionmaker(self.engine).begin() as db:
            left = {key: (db.get(ProductAudit, key).user_id, db.get(ProductAudit, key).details) for key in (3, 4)}
        self.assertEqual(left, {3: (None, {}), 4: (13, {"role_id": 1})})
