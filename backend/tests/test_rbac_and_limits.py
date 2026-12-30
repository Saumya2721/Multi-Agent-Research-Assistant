"""Unit tests for Module A3: RBAC, internal M2M guard, and auth rate limiting."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.core.dependencies import internal_key_matches
from backend.core.rate_limit import clear_rate_limit_buckets
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore


class FakeQueue:
    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        return None


class TestRbacM2mAndRateLimit(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_buckets()
        self.store = InMemoryStore()
        self.auth_service = InMemoryAuthService()
        self.app = create_app(store=self.store, queue=FakeQueue(), auth_service=self.auth_service)
        self.client = TestClient(self.app)

        # Create one regular user and one admin
        u_resp = self.auth_service.signup("regular_user", "user@example.com", "Password123!")
        a_resp = self.auth_service.signup("admin_user", "admin@example.com", "Password123!")
        self.auth_service.mark_verified("user@example.com")
        self.auth_service.mark_verified("admin@example.com")
        self.user_id = u_resp["user"]["id"]
        self.admin_id = a_resp["user"]["id"]
        self.auth_service.set_role(self.admin_id, "admin")

    def test_regular_user_denied_on_admin_routes(self) -> None:
        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.user_id, email="user@example.com", email_verified=True
        )
        self.assertEqual(self.client.get("/admin/users").status_code, 403)
        self.assertEqual(self.client.post(f"/admin/users/{self.admin_id}/suspend").status_code, 403)
        self.assertEqual(
            self.client.patch(f"/admin/users/{self.user_id}/role", json={"role": "admin"}).status_code,
            403,
        )

    def test_admin_can_list_suspend_unsuspend_and_manage_roles(self) -> None:
        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.admin_id, email="admin@example.com", email_verified=True
        )
        listed = self.client.get("/admin/users")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 2)

        # Self-suspend & self-demote blocked
        self.assertEqual(self.client.post(f"/admin/users/{self.admin_id}/suspend").status_code, 400)
        self.assertEqual(
            self.client.patch(f"/admin/users/{self.admin_id}/role", json={"role": "user"}).status_code,
            400,
        )

        # Suspend & unsuspend regular user
        sus = self.client.post(f"/admin/users/{self.user_id}/suspend")
        self.assertEqual(sus.status_code, 200)
        self.assertIsNotNone(sus.json()["suspended_at"])
        unsus = self.client.post(f"/admin/users/{self.user_id}/unsuspend")
        self.assertEqual(unsus.status_code, 200)
        self.assertIsNone(unsus.json()["suspended_at"])

        # Promote and demote regular user
        promoted = self.client.patch(f"/admin/users/{self.user_id}/role", json={"role": "admin"})
        self.assertEqual(promoted.status_code, 200)
        self.assertEqual(promoted.json()["role"], "admin")
        demoted = self.client.patch(f"/admin/users/{self.user_id}/role", json={"role": "user"})
        self.assertEqual(demoted.status_code, 200)
        self.assertEqual(demoted.json()["role"], "user")

    def test_suspended_admin_denied_on_admin_routes(self) -> None:
        self.auth_service.set_suspended(self.admin_id, True)
        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.admin_id, email="admin@example.com", email_verified=True
        )
        res = self.client.get("/admin/users")
        self.assertEqual(res.status_code, 403)
        self.assertIn("suspended", res.json()["detail"].lower())

    def test_internal_service_key_constant_time_and_rejects_placeholders(self) -> None:
        self.assertFalse(internal_key_matches("", "anything"))
        self.assertFalse(internal_key_matches("changeme", "changeme"))
        self.assertFalse(internal_key_matches("super-secret-xyz", "wrong-key"))
        self.assertTrue(internal_key_matches("super-secret-xyz", "super-secret-xyz"))

        with patch.object(backend_config, "internal_service_key", "prod-m2m-secret-999"):
            # Missing or user JWT rejected
            self.assertEqual(self.client.get("/internal/ping").status_code, 401)
            self.assertEqual(
                self.client.get("/internal/ping", headers={"Authorization": "Bearer user-jwt"}).status_code,
                401,
            )
            self.assertEqual(
                self.client.get("/internal/ping", headers={"X-Internal-Service-Key": "wrong"}).status_code,
                401,
            )
            ok = self.client.get(
                "/internal/ping", headers={"X-Internal-Service-Key": "prod-m2m-secret-999"}
            )
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.json()["auth"], "internal_service")

    def test_auth_rate_limiter_returns_429(self) -> None:
        with patch.object(backend_config, "auth_rate_limit_per_minute", 2):
            self.assertEqual(
                self.client.post("/auth/forgot-password", json={"email": "a@example.com"}).status_code,
                200,
            )
            self.assertEqual(
                self.client.post("/auth/forgot-password", json={"email": "a@example.com"}).status_code,
                200,
            )
            blocked = self.client.post("/auth/forgot-password", json={"email": "a@example.com"})
            self.assertEqual(blocked.status_code, 429)

    def test_max_papers_limit_is_admin_controlled_and_enforced(self) -> None:
        limits = self.client.get("/config/limits").json()
        self.assertEqual(limits["default_max_papers"], 4)
        self.assertEqual(limits["max_papers_limit"], 4)

        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.user_id, email="user@example.com", email_verified=True
        )
        run = self.client.post("/runs", json={"topic": "Clamped Max Papers", "max_papers": 10}).json()
        self.assertEqual(run["options"]["max_papers"], 4)
        self.assertEqual(self.client.patch("/admin/settings", json={"max_papers_limit": 8}).status_code, 403)

        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.admin_id, email="admin@example.com", email_verified=True
        )
        upd = self.client.patch("/admin/settings", json={"default_max_papers": 6, "max_papers_limit": 8})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["default_max_papers"], 6)
        self.assertEqual(upd.json()["max_papers_limit"], 8)


if __name__ == "__main__":
    unittest.main()
