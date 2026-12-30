"""Offline unit tests for multi-agent Manim explainer pipeline & AST validator."""

from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from llm.explainer import (
    build_fallback_manim_code,
    build_fallback_storyboard,
    curate_explainer_chunks,
    generate_manim_code,
    run_explainer_pipeline,
    validate_manim_code,
)
from llm.tools.manim_mcp import render_via_manim_mcp
from llm.tools.mcp_client import MCPClientManager
from llm.tools.mcp_config import MCPServerConfig


class TestManimExplainerPipeline(unittest.TestCase):
    def _sample_papers(self) -> list[dict]:
        return [
            {
                "paper_id": "p1",
                "title": "Dense Retrieval for RAG",
                "abstract": "Dense passage retrieval architecture improves accuracy by 18% on QA benchmarks.",
                "summary": {
                    "tldr": "Dense retrieval grounds LLM answers in retrieved passages.",
                    "problem": "LLMs hallucinate when relying only on parametric memory.",
                    "method": "Dual-encoder architecture embeds queries and passages into shared vectors.",
                    "findings": "Recall@5 reached 82.4% vs 61.0% for BM25.",
                    "limitations": "Higher index memory footprint than sparse search.",
                },
                "claims": [
                    {"claim_id": "c1", "claim_text": "Dense retrieval improves Recall@5 by 21.4%.", "verification_status": "supported"}
                ],
                "sections": {
                    "Method": "The architecture uses a two-stage pipeline: query encoding into 384-dim vectors, followed by HNSW similarity search and cross-attention reranking.",
                    "Results": "On Natural Questions, accuracy improved by 18.2% with 120ms latency trade-off compared to lexical retrieval.",
                    "Limitations": "Index updates require re-embedding chunks and fail on out-of-domain terminology without fine-tuning.",
                },
            }
        ]

    def test_ast_validator_blocks_unsafe_imports_calls_and_dunders(self) -> None:
        bad_cases = [
            ("import os\nfrom manim import *\nclass S(Scene):\n  def construct(self): os.system('ls')", "Disallowed import 'os'"),
            ("import subprocess\nfrom manim import *\nclass S(Scene):\n  def construct(self): pass", "Disallowed import 'subprocess'"),
            ("from manim import *\nclass S(Scene):\n  def construct(self): eval('1+1')", "Disallowed call 'eval()'"),
            ("from manim import *\nclass S(Scene):\n  def construct(self): open('/etc/passwd')", "Disallowed call 'open()'"),
            ("from manim import *\nclass S(Scene):\n  def construct(self): x = ().__class__.__subclasses__()", "Disallowed attribute access"),
            ("from manim import *\ndef helper(): pass", "No Manim Scene subclass"),
            ("def broken(:", "Syntax error"),
        ]
        for code, expected in bad_cases:
            res = validate_manim_code(code)
            self.assertFalse(res["valid"], f"Should reject: {code}")
            self.assertTrue(any(expected in e for e in res["errors"]), f"Expected '{expected}' in {res['errors']}")

    def test_ast_validator_accepts_safe_latex_free_scene(self) -> None:
        sb = build_fallback_storyboard(
            topic="RAG Architecture",
            selected_chunks=[{"chunk_id": "c1", "title": "RAG", "section": "Method", "content": "Dual encoder retrieves top chunks."}],
        )
        code = build_fallback_manim_code(sb)
        res = validate_manim_code(code, use_latex=False)
        self.assertTrue(res["valid"], res["errors"])
        self.assertEqual(res["scene_classes"], ["PaperExplainer"])
        self.assertEqual(res["warnings"], [])

    def test_curator_prefers_rag_chunks_and_runs_end_to_end_offline(self) -> None:
        rag_chunks = [
            {"chunk_key": "r1", "paper_id": "p1", "title": "RAG", "section": "Method", "content": "Dual-encoder vector architecture pipeline embeds queries and passages into dense space."},
            {"chunk_key": "r2", "paper_id": "p1", "title": "RAG", "section": "Results", "content": "Benchmark accuracy improved 18.2% over BM25 baseline with latency trade-off."},
            {"chunk_key": "r3", "paper_id": "p1", "title": "RAG", "section": "Appendix", "content": "Thank you to anonymous reviewers for helpful formatting suggestions on tables."},
        ]
        with patch("llm.explainer.curator.settings.groq_api_key", ""), patch(
            "llm.explainer.storyboard.settings.groq_api_key", ""
        ), patch("llm.explainer.codegen.settings.groq_api_key", ""):
            curation = curate_explainer_chunks(
                topic="RAG",
                papers=self._sample_papers(),
                rag_chunks=rag_chunks,
                max_chunks=2,
            )
            picked_ids = {c["chunk_id"] for c in curation["selected_chunks"]}
            self.assertIn("r1", picked_ids)
            self.assertNotIn("r3", picked_ids)

            out = run_explainer_pipeline(
                topic="RAG",
                papers=self._sample_papers(),
                rag_chunks=rag_chunks,
                expertise_level="beginner",
                max_chunks=2,
            )
            self.assertEqual(out["validation_status"], "valid")
            self.assertEqual(out["scene_class"], "PaperExplainer")
            self.assertEqual(len(out["storyboard"]["curated_chunks"]), 2)
            self.assertGreaterEqual(len(out["storyboard"]["scenes"]), 2)

    def test_codegen_retries_once_on_invalid_ast_then_succeeds(self) -> None:
        bad_resp = SimpleNamespace(content="```python\nimport os\nfrom manim import *\nclass PaperExplainer(Scene):\n    def construct(self): pass\n```")
        good_resp = SimpleNamespace(content="```python\nfrom manim import *\nclass PaperExplainer(Scene):\n    def construct(self):\n        t = Text('Clean')\n        self.play(FadeIn(t))\n```")
        fake_llm = MagicMock()
        fake_llm.invoke.side_effect = [bad_resp, good_resp]

        sb = build_fallback_storyboard(topic="Clean", selected_chunks=[])
        with patch("llm.explainer.codegen.settings.groq_api_key", "fake-key"), patch(
            "llm.explainer.codegen.ChatGroq", return_value=fake_llm
        ):
            res = generate_manim_code(storyboard=sb, use_latex=False)
            self.assertTrue(res["validation"]["valid"])
            self.assertEqual(res["method"], "groq_codegen_repaired")
            self.assertEqual(fake_llm.invoke.call_count, 2)

    def test_manim_mcp_render_hook_via_policy_registry(self) -> None:
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42"

        class FakeSession:
            async def list_tools(self):
                return SimpleNamespace(
                    tools=[
                        SimpleNamespace(
                            name="render_manim_scene",
                            inputSchema={
                                "properties": {"code": {}, "scene_class": {}, "quality": {}},
                                "required": ["code", "scene_class"],
                            },
                        )
                    ]
                )

            async def call_tool(self, name, args):
                assert name == "render_manim_scene"
                return json.dumps({"video_base64": base64.b64encode(fake_mp4).decode("ascii")})

        @asynccontextmanager
        async def _opener(_cfg):
            yield FakeSession()

        disabled_mgr = MCPClientManager(
            servers=[MCPServerConfig(name="manim", enabled=False, transport="streamable_http", url="http://localhost:8090/mcp")],
            session_opener=_opener,
        )
        self.assertEqual(
            render_via_manim_mcp(code="pass", scene_class="PaperExplainer", user_id="u1", manager=disabled_mgr)["status"],
            "unavailable",
        )

        enabled_mgr = MCPClientManager(
            servers=[
                MCPServerConfig(
                    name="manim",
                    enabled=True,
                    transport="streamable_http",
                    url="http://localhost:8090/mcp",
                    tool_allowlist={"render_manim_scene"},
                    read_only_tools=set(),
                )
            ],
            session_opener=_opener,
        )
        res = render_via_manim_mcp(
            code="from manim import *\nclass PaperExplainer(Scene):\n def construct(self): pass",
            scene_class="PaperExplainer",
            user_id="u1",
            manager=enabled_mgr,
        )
        self.assertEqual(res["status"], "ready")
        self.assertEqual(res["video_bytes"], fake_mp4)


if __name__ == "__main__":
    unittest.main()
