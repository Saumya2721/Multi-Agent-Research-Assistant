"""Unit tests for llm/rag/ and llm/cache/."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llm.cache.cache import Cache
from llm.rag.indexer import _chunk_paper, build_collection_name
from llm.rag.query import query_papers


class TestRagAndCache(unittest.TestCase):
    def test_build_collection_name_prefers_run_id(self) -> None:
        self.assertEqual(build_collection_name("Some Topic", run_id="run-uuid-1"), "run_run-uuid-1")
        self.assertEqual(build_collection_name("Some Topic!"), "research_some_topic")

    def test_chunk_paper_splits_sections(self) -> None:
        paper = {
            "paper_id": "p1",
            "title": "Test Paper",
            "sections": {"Abstract": "Short abstract text.", "Method": "Word " * 200},
        }
        chunks = _chunk_paper(paper)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(chunks[0]["paper_id"], "p1")

    def test_query_papers_handles_missing_keys_cleanly(self) -> None:
        with tempfile.TemporaryDirectory():
            from llm.core.config import settings

            orig_hf, orig_chroma = settings.hf_api_key, settings.chroma_api_key
            try:
                settings.hf_api_key = ""
                settings.chroma_api_key = ""
                res = query_papers("Topic", "Question?", run_id="r1")
                self.assertIn("not set", res["error"])
                self.assertEqual(res["sources"], [])
            finally:
                settings.hf_api_key = orig_hf
                settings.chroma_api_key = orig_chroma

    def test_sqlite_cache_set_get_and_expiry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "test_cache.db")
            c = Cache(db_path=db_path)
            try:
                c.set("papers", [{"title": "A"}], "topic-1")
                self.assertEqual(c.get("papers", "topic-1"), [{"title": "A"}])
                c.ttl_seconds = -1
                self.assertIsNone(c.get("papers", "topic-1"))
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
