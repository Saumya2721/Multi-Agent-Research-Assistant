"""RBAC test for GET /admin/mcp/status."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore


class FakeQueue:
    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        return None


class TestAdminMcpStatus(unittest.TestCase):
    def setUp(self) -> None:
        self.auth = InMemoryAuthService()
        self.app = create_app(store=InMemoryStore(), queue=FakeQueue(), auth_service=self.auth)
        self.client = TestClient(self.app)
        u = self.auth.signup("mcp_user", "u@example.com", "Password123!")
        a = self.auth.signup("mcp_admin", "a@example.com", "Password123!")
        self.auth.mark_verified("u@example.com")
        self.auth.mark_verified("a@example.com")
        self.user_id = u["user"]["id"]
        self.admin_id = a["user"]["id"]
        self.auth.set_role(self.admin_id, "admin")

    def test_mcp_status_requires_admin(self) -> None:
        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.user_id, email="u@example.com", email_verified=True
        )
        self.assertEqual(self.client.get("/admin/mcp/status").status_code, 403)

        self.app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            id=self.admin_id, email="a@example.com", email_verified=True
        )
        res = self.client.get("/admin/mcp/status")
        self.assertEqual(res.status_code, 200)
        servers = res.json()["servers"]
        self.assertEqual(servers[0]["name"], "github")
        self.assertFalse(servers[0]["enabled"])


if __name__ == "__main__":
    unittest.main()
