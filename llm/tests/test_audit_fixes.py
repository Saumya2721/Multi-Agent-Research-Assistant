"""Targeted regression tests for MCP timeout, thread-safe rate limits, and SSRF redirects."""

from __future__ import annotations

import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from llm.agents.fulltext import _fetch_and_parse_pdf
from llm.tools.policy import ToolPolicyError, ToolPolicyRegistry, ToolSpec


class TestLLMAuditFixes(unittest.TestCase):
    def test_mcp_timeout_returns_promptly_on_blocking_handler(self) -> None:
        release = threading.Event()

        def _stuck(_args: dict) -> str:
            release.wait(timeout=5.0)
            return "too late"

        registry = ToolPolicyRegistry(max_concurrent_calls=2)
        registry.register(
            ToolSpec(
                name="slow.tool",
                handler=_stuck,
                allowed_keys=set(),
                timeout_seconds=0.1,
            )
        )
        t0 = time.monotonic()
        with self.assertRaises(ToolPolicyError) as ctx:
            registry.invoke("slow.tool", {}, user_id="u1")
        elapsed = time.monotonic() - t0
        release.set()
        self.assertIn("timed out", str(ctx.exception))
        # Must NOT block waiting for the 5s handler thread on executor shutdown
        self.assertLess(elapsed, 1.0)

    def test_policy_executor_saturates_with_bounded_threads(self) -> None:
        release = threading.Event()

        def _stuck(_args: dict) -> str:
            release.wait(timeout=5.0)
            return "done"

        before = len([t for t in threading.enumerate() if t.name.startswith("tool-policy-")])
        registry = ToolPolicyRegistry(max_concurrent_calls=2)
        registry.register(
            ToolSpec(
                name="stuck.tool",
                handler=_stuck,
                allowed_keys=set(),
                timeout_seconds=0.05,
                rate_limit_per_minute=20,
            )
        )
        try:
            # Fill both slots with timed-out stuck handlers
            for _ in range(2):
                with self.assertRaises(ToolPolicyError) as ctx:
                    registry.invoke("stuck.tool", {}, user_id="u1")
                self.assertIn("timed out", str(ctx.exception))

            # Next call must fail fast with saturation instead of spawning a 3rd thread
            t0 = time.monotonic()
            with self.assertRaises(ToolPolicyError) as sat_ctx:
                registry.invoke("stuck.tool", {}, user_id="u1")
            self.assertIn("saturated", str(sat_ctx.exception))
            self.assertLess(time.monotonic() - t0, 0.2)
            after = len([t for t in threading.enumerate() if t.name.startswith("tool-policy-")])
            self.assertLessEqual(after - before, 2)
        finally:
            release.set()

    def test_policy_rate_limit_thread_safe(self) -> None:
        registry = ToolPolicyRegistry()
        registry.register(
            ToolSpec(
                name="fast.tool",
                handler=lambda _a: "ok",
                allowed_keys=set(),
                rate_limit_per_minute=5,
            )
        )
        ok_count = 0
        err_count = 0
        lock = threading.Lock()

        def _worker() -> None:
            nonlocal ok_count, err_count
            try:
                registry.invoke("fast.tool", {}, user_id="u1")
                with lock:
                    ok_count += 1
            except ToolPolicyError:
                with lock:
                    err_count += 1

        threads = [threading.Thread(target=_worker) for _ in range(15)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(ok_count, 5)
        self.assertEqual(err_count, 10)

    def test_fulltext_blocks_redirect_to_loopback(self) -> None:
        redirect_resp = MagicMock()
        redirect_resp.status_code = 302
        redirect_resp.headers = {"Location": "http://127.0.0.1:8000/secret.pdf"}

        def _fake_safe(url: str) -> bool:
            return "public.example.com" in url

        with patch("llm.agents.fulltext.cache.get", return_value=None), patch(
            "llm.agents.fulltext._is_safe_public_url", side_effect=_fake_safe
        ), patch("llm.agents.fulltext.requests.get", return_value=redirect_resp) as mock_get:
            full_text, sections, abstract_only, cov = _fetch_and_parse_pdf(
                "https://public.example.com/paper.pdf",
                paper_id="p-ssrf",
                abstract="Fallback abstract.",
            )
            self.assertIsNone(full_text)
            self.assertIsNone(sections)
            self.assertTrue(abstract_only)
            self.assertEqual(cov["acquisition_error"], "unsafe_url_blocked")
            # Called only once — never followed redirect to 127.0.0.1
            self.assertEqual(mock_get.call_count, 1)
            self.assertFalse(mock_get.call_args.kwargs.get("allow_redirects", True))


if __name__ == "__main__":
    unittest.main()
