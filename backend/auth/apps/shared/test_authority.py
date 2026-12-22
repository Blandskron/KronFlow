"""Task 22: Auth stops authorizing an actor whose authority is external."""

from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.security.services import create_password_reset_token, introspect_token
from apps.shared.authority import AuthorityModelBackend, auth_allowed

PASSWORD = "Synthetic-Example-22"


def answer(status):
    return Mock(status_code=status, json=lambda: {"authority": "auth"} if status == 200 else {})


class AuthorityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="authority", email="authority@example.com", password=PASSWORD
        )
        self.user.profile.email_verified_at = timezone.now()
        self.user.profile.save()

    def login(self):
        return APIClient().post(
            "/api/v1/auth/login/", {"email": self.user.email, "password": PASSWORD}, format="json"
        )

    def me(self, access):
        return APIClient().get("/api/v1/auth/me/", HTTP_AUTHORIZATION=f"Bearer {access}").status_code

    def refresh(self, token):
        return APIClient().post("/api/v1/auth/refresh/", {"refresh": token}, format="json")

    @patch("apps.shared.authority.requests.post")
    def test_default_never_consults_another_authority(self, post):
        tokens = self.login().data["data"]
        self.assertEqual(self.me(tokens["access"]), 200)
        self.assertEqual(self.refresh(tokens["refresh"]).status_code, 200)
        self.assertEqual(AuthorityModelBackend().get_user(self.user.pk), self.user)
        post.assert_not_called()

    def test_every_auth_path_is_closed_when_denied_or_unavailable(self):
        tokens = self.login().data["data"]
        code = create_password_reset_token(self.user)
        pilot = override_settings(
            IDENTITY_AUTHORITY_ENFORCED=True,
            ADMIN_PILOT_URL="http://localhost:18091",
            ADMIN_PILOT_INTERNAL_TOKEN="context-example",
        )
        # Only the authority boundary is under test, not the administrative facade.
        facade = patch("apps.tenants.admin_facade.AdminFacade.__call__", lambda self, request: self.get_response(request))
        # A healthy Redis: without it the pilot already denies every token as revoked.
        redis = Mock(mget=lambda keys: [None] * len(keys))
        revocation = patch("apps.sessions.revocation._get_redis_client", return_value=redis)
        with pilot, facade, revocation, patch("apps.shared.authority.requests.post") as post:
            for outcome in (answer(403), answer(503), answer(302), requests.ConnectionError()):
                post.side_effect = [outcome] * 20
                with self.subTest(outcome=outcome):
                    cache.clear()
                    self.assertEqual(self.me(tokens["access"]), 401)
                    self.assertEqual(self.login().status_code, 403)
                    self.assertEqual(self.refresh(tokens["refresh"]).status_code, 401)
                    self.assertEqual(introspect_token(tokens["access"]), {"active": False, "reason": "authority"})
                    self.assertIsNone(AuthorityModelBackend().get_user(self.user.pk))
                    reset = APIClient().post(
                        "/api/v1/auth/password/reset/",
                        {"email": self.user.email, "token": code, "new_password": "Another-Example-22"},
                        format="json",
                    )
                    self.assertEqual(reset.status_code, 400)
            self.user.refresh_from_db()
            self.assertTrue(self.user.check_password(PASSWORD))
            post.side_effect = None
            post.return_value = answer(200)
            self.assertEqual(self.me(tokens["access"]), 200)
            self.assertEqual(self.refresh(tokens["refresh"]).status_code, 200)
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertIsInstance(post.call_args.kwargs["json"]["issued_at"], float)

    @override_settings(
        IDENTITY_AUTHORITY_ENFORCED=True,
        ADMIN_PILOT_URL="http://operational:8001",
        ADMIN_PILOT_INTERNAL_TOKEN="context-example",
    )
    @patch("apps.shared.authority.requests.post")
    def test_plain_http_outside_loopback_is_refused(self, post):
        self.assertFalse(auth_allowed(self.user.pk))
        post.assert_not_called()
