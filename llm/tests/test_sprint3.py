"""Unit tests for Sprint 3 LLM modules: scholarly adapters, GitHub extraction, tool policy & objective eval."""

from __future__ import annotations

import time
import unittest
from unittest.mock import patch

from llm.eval.objective_eval import run_objective_eval
from llm.providers.scholarly import (
    OpenAlexProvider,
    build_default_providers,
    extract_code_links,
)
from llm.providers.scholarly.openalex import _reconstruct_abstract
from llm.tools import ToolPolicyError, ToolPolicyRegistry, ToolSpec


class TestSprint3AdaptersPolicyAndEval(unittest.TestCase):
    def test_scholarly_adapters_and_openalex_normalization(self) -> None:
        providers = build_default_providers(
            arxiv_fn=lambda q, m: ([{"title": "A"}], None),
            s2_fn=lambda q, m: ([], "HTTP 429 rate limited"),
            crossref_fn=lambda q, m: ([], None),
            include_openalex=False,
        )
        self.assertEqual([p.name for p in providers], ["arxiv", "semantic_scholar", "crossref"])

        r_arxiv = providers[0].search("rag", 3)
        self.assertEqual(r_arxiv.status, "ok")
        r_s2 = providers[1].search("rag", 3)
        self.assertEqual(r_s2.status, "rate_limited")
        self.assertTrue(r_s2.rate_limited)
        r_cr = providers[2].search("rag", 3)
        self.assertEqual(r_cr.status, "empty")

        self.assertEqual(
            _reconstruct_abstract({"hello": [0], "world": [1], "rag": [2]}),
            "hello world rag",
        )
        oa = OpenAlexProvider()
        self.assertEqual(oa.name, "openalex")

    def test_github_code_link_extraction_and_labeling(self) -> None:
        paper = {
            "abstract": "Our code is available at https://github.com/org/my-rag-repo.git. "
            "Inspired by https://github.com/other/baseline.",
        }
        links = extract_code_links(paper)
        self.assertEqual(len(links), 2)
        self.assertEqual(links[0]["repo"], "org/my-rag-repo")
        self.assertEqual(links[0]["label"], "author_linked")
        self.assertFalse(links[0]["verified_reproducible"])
        self.assertEqual(links[1]["label"], "inferred")

    def test_tool_policy_registry_enforces_allowlist_schema_domain_rate_and_timeout(self) -> None:
        reg = ToolPolicyRegistry()
        reg.register(
            ToolSpec(
                name="fetch_doc",
                handler=lambda args: f"Fetched {args['url']}",
                allowed_keys={"url"},
                required_keys={"url"},
                read_only=True,
                timeout_seconds=1.0,
                rate_limit_per_minute=2,
                allowed_domains={"arxiv.org"},
                untrusted_output=True,
            )
        )
        reg.register(
            ToolSpec(
                name="write_db",
                handler=lambda args: "written",
                allowed_keys={"x"},
                read_only=False,
            )
        )
        reg.register(
            ToolSpec(
                name="slow_tool",
                handler=lambda args: (time.sleep(0.5), "done")[1],
                allowed_keys=set(),
                timeout_seconds=0.05,
            )
        )

        # Unknown tool rejected
        with self.assertRaises(ToolPolicyError):
            reg.invoke("evil_tool", {}, user_id="u1")

        # Mutating tool blocked by default
        with self.assertRaises(ToolPolicyError):
            reg.invoke("write_db", {"x": 1}, user_id="u1")

        # Unexpected arg rejected
        with self.assertRaises(ToolPolicyError):
            reg.invoke("fetch_doc", {"url": "https://arxiv.org/abs/1", "extra": 1}, user_id="u1")

        # Disallowed domain rejected
        with self.assertRaises(ToolPolicyError):
            reg.invoke("fetch_doc", {"url": "https://evil.example.com/payload"}, user_id="u1")

        # Allowed call wraps untrusted content
        out = reg.invoke("fetch_doc", {"url": "https://arxiv.org/abs/2401.00001"}, user_id="u1")
        self.assertTrue(out["untrusted"])
        self.assertIn("UNTRUSTED_DATA", out["data"])

        # Rate limit hit on 3rd call within 60s
        reg.invoke("fetch_doc", {"url": "https://arxiv.org/abs/2401.00002"}, user_id="u1")
        with self.assertRaises(ToolPolicyError):
            reg.invoke("fetch_doc", {"url": "https://arxiv.org/abs/2401.00003"}, user_id="u1")

        # Timeout enforced
        with self.assertRaises(ToolPolicyError):
            reg.invoke("slow_tool", {}, user_id="u1")

    def test_objective_eval_runs_deterministically(self) -> None:
        report = run_objective_eval()
        self.assertIn("dataset_version", report["metadata"])
        self.assertEqual(report["duplicate_suppression_rate"], 1.0)
        self.assertEqual(report["novelty_precision"], 1.0)
        self.assertEqual(report["novelty_recall"], 1.0)
        self.assertEqual(report["missed_update_rate"], 0.0)
        self.assertEqual(report["notification_noise_rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
