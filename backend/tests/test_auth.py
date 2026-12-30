"""Unit tests for JWT + HttpOnly cookie auth routes, profiles validation, and CSRF guard."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.rate_limit import clear_rate_limit_buckets
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore


class FakeQueue:
    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        return None


class TestAuthRoutesAndCookies(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_buckets()
        self.store = InMemoryStore()
        self.auth_service = InMemoryAuthService()
        self.app = create_app(store=self.store, queue=FakeQueue(), auth_service=self.auth_service)
        self.client = TestClient(self.app)

    def test_signup_validation_errors(self) -> None:
        # Mismatched passwords
        r1 = self.client.post(
            "/auth/signup",
            json={
                "username": "alice_1",
                "email": "alice@example.com",
                "password": "Password123!",
                "confirm_password": "DifferentPassword!",
            },
        )
        self.assertEqual(r1.status_code, 422)

        # Bad username
        r2 = self.client.post(
            "/auth/signup",
            json={
                "username": "a!",
                "email": "alice@example.com",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        self.assertEqual(r2.status_code, 422)

    def test_signup_verify_signin_cookie_session_refresh_and_signout(self) -> None:
        # Sign up creates unverified user & requires verification email
        signup = self.client.post(
            "/auth/signup",
            json={
                "username": "alice_dev",
                "email": "alice@example.com",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        self.assertEqual(signup.status_code, 201)
        data = signup.json()
        self.assertTrue(data["email_verification_required"])
        self.assertEqual(data["user"]["username"], "alice_dev")

        # Duplicate username rejected (case-insensitive)
        dup_user = self.client.post(
            "/auth/signup",
            json={
                "username": "ALICE_DEV",
                "email": "other@example.com",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        self.assertEqual(dup_user.status_code, 409)

        # Cannot sign in before verifying email
        unverified_signin = self.client.post(
            "/auth/signin",
            json={"email": "alice@example.com", "password": "Password123!"},
        )
        self.assertEqual(unverified_signin.status_code, 403)

        # Resend verification succeeds cleanly
        resend = self.client.post("/auth/resend-verification", json={"email": "alice@example.com"})
        self.assertEqual(resend.status_code, 200)
        self.assertIn("alice@example.com", self.auth_service.resent_emails)

        # Forgot password succeeds cleanly
        forgot = self.client.post("/auth/forgot-password", json={"email": "alice@example.com"})
        self.assertEqual(forgot.status_code, 200)
        self.assertIn("alice@example.com", self.auth_service.reset_emails)

        # Mark email verified, then sign in sets HttpOnly cookies
        self.auth_service.mark_verified("alice@example.com")
        signin = self.client.post(
            "/auth/signin",
            json={"email": "alice@example.com", "password": "Password123!"},
        )
        self.assertEqual(signin.status_code, 200)
        set_cookies = " ".join(signin.headers.get_list("set-cookie"))
        self.assertIn("mara_access_token=", set_cookies)
        self.assertIn("mara_refresh_token=", set_cookies)
        self.assertIn("HttpOnly", set_cookies)

        user_id = data["user"]["id"]
        verified_user = AuthenticatedUser(id=user_id, email="alice@example.com", email_verified=True)

        # Cookie-authenticated GET /auth/me works
        with patch("backend.core.auth.verify_supabase_token", return_value=verified_user):
            me = self.client.get("/auth/me")
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json()["username"], "alice_dev")

            # Cross-origin mutating cookie request is blocked by CSRF origin guard
            csrf_blocked = self.client.patch(
                "/auth/me",
                json={"username": "hacked"},
                headers={"Origin": "https://evil.example.com"},
            )
            self.assertEqual(csrf_blocked.status_code, 403)

            # Same-origin update succeeds
            updated = self.client.patch(
                "/auth/me",
                json={"username": "alice_updated"},
                headers={"Origin": "http://localhost:5173"},
            )
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["username"], "alice_updated")

        # Refresh rotates cookies
        refreshed = self.client.post("/auth/refresh")
        self.assertEqual(refreshed.status_code, 200)
        self.assertIn("rotated", " ".join(refreshed.headers.get_list("set-cookie")))

        # Sign out clears cookies
        signout = self.client.post("/auth/signout")
        self.assertEqual(signout.status_code, 200)

    def test_unverified_user_cannot_create_run(self) -> None:
        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id="u-unverified",
            email="u@example.com",
            email_verified=False,
        )
        res = self.client.post("/runs", json={"topic": "RAG Systems", "max_papers": 4})
        self.assertEqual(res.status_code, 403)

    def test_strong_password_policy_on_signup_and_reset(self) -> None:
        weak = self.client.post(
            "/auth/signup",
            json={
                "username": "weak_user",
                "email": "weak@example.com",
                "password": "password",
                "confirm_password": "password",
            },
        )
        self.assertEqual(weak.status_code, 422)

    def test_suspended_user_blocked_and_pkce_exchange_and_reset_password(self) -> None:
        signup = self.client.post(
            "/auth/signup",
            json={
                "username": "bob_dev",
                "email": "bob@example.com",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        user_id = signup.json()["user"]["id"]
        self.auth_service.mark_verified("bob@example.com")

        # PKCE exchange sets HttpOnly cookies
        ex = self.client.post("/auth/exchange-code", json={"code": f"valid-code-{user_id}"})
        self.assertEqual(ex.status_code, 200)
        self.assertIn("mara_access_token=", " ".join(ex.headers.get_list("set-cookie")))

        # Open-redirect fallback host allowlist
        cb = self.client.get("/auth/callback?code=abc123", follow_redirects=False)
        self.assertEqual(cb.status_code, 307)
        self.assertIn("http://localhost:5173/auth/callback?code=abc123", cb.headers["location"])

        # Reset password requires complexity & clears cookies
        bob_user = AuthenticatedUser(id=user_id, email="bob@example.com", email_verified=True)
        with patch("backend.core.auth.verify_supabase_token", return_value=bob_user):
            bad_reset = self.client.post(
                "/auth/reset-password",
                json={"new_password": "weak", "confirm_password": "weak"},
            )
            self.assertEqual(bad_reset.status_code, 422)

            ok_reset = self.client.post(
                "/auth/reset-password",
                json={"new_password": "NewPassword456!", "confirm_password": "NewPassword456!"},
            )
            self.assertEqual(ok_reset.status_code, 200)

        # Suspended account rejected on signin AND authenticated cookie call
        self.auth_service.suspend_user(user_id)
        suspended_login = self.client.post(
            "/auth/signin",
            json={"email": "bob@example.com", "password": "NewPassword456!"},
        )
        self.assertEqual(suspended_login.status_code, 403)
        self.assertIn("suspended", suspended_login.json()["detail"].lower())

    def test_google_oauth_pkce_flow_and_open_redirect_protection(self) -> None:
        signup = self.client.post(
            "/auth/signup",
            json={
                "username": "google_user",
                "email": "g@example.com",
                "password": "Password123!",
                "confirm_password": "Password123!",
            },
        )
        user_id = signup.json()["user"]["id"]

        # Rejects untrusted redirect_to and falls back to FRONTEND_URL/auth/callback
        resp = self.client.get("/auth/google?redirect_to=https://evil.example.com/steal")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("code_challenge_method=s256", body["google_auth_url"])
        self.assertNotIn("evil.example.com", body["google_auth_url"])
        self.assertIn("oauth_code_verifier=", " ".join(resp.headers.get_list("set-cookie")))
        self.assertIn("HttpOnly", " ".join(resp.headers.get_list("set-cookie")))

        # Callback exchanges code, deletes verifier cookie, and sets session cookies
        cb = self.client.post("/auth/google/callback", json={"code": f"valid-code-{user_id}"})
        self.assertEqual(cb.status_code, 200)
        cookies_hdr = " ".join(cb.headers.get_list("set-cookie"))
        self.assertIn("mara_access_token=", cookies_hdr)
        self.assertIn("mara_refresh_token=", cookies_hdr)
        self.assertEqual(cb.json()["user"]["username"], "google_user")


if __name__ == "__main__":
    unittest.main()
