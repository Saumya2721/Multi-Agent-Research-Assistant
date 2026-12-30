"""Unit tests for llm/rag/ and llm/cache/."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from unittest.mock import MagicMock, patch

from llm.cache.cache import Cache, _make_key
from llm.rag.indexer import _chunk_paper, _embed_texts, build_collection_name, index_papers_for_rag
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
        from llm.core.config import settings

        orig = (
            settings.hf_api_key,
            settings.chroma_api_key,
            settings.cloudflare_account_id,
            settings.embedding_api_key,
            settings.vector_store,
        )
        try:
            settings.hf_api_key = ""
            settings.chroma_api_key = ""
            settings.cloudflare_account_id = ""
            settings.embedding_api_key = ""
            settings.vector_store = "chroma"
            res = query_papers("Topic", "Question?", run_id="r1")
            self.assertTrue(res["error"])
            self.assertEqual(res["sources"], [])
        finally:
            (
                settings.hf_api_key,
                settings.chroma_api_key,
                settings.cloudflare_account_id,
                settings.embedding_api_key,
                settings.vector_store,
            ) = orig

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

    def test_index_papers_for_rag_reports_skipped_and_not_applicable(self) -> None:
        from llm.core.config import settings

        orig = (
            settings.hf_api_key,
            settings.chroma_api_key,
            settings.cloudflare_account_id,
            settings.embedding_api_key,
            settings.vector_store,
        )
        try:
            settings.hf_api_key = ""
            settings.chroma_api_key = ""
            settings.cloudflare_account_id = ""
            settings.embedding_api_key = ""
            settings.vector_store = "chroma"
            skipped = index_papers_for_rag({"topic": "RAG", "run_id": "r1", "papers_with_text": [{"paper_id": "p1", "title": "T", "abstract": "A"}]})
            self.assertEqual(skipped["rag_status"], "skipped")
            self.assertEqual(skipped["branch_statuses"]["rag_indexing"], "skipped")
            self.assertFalse(skipped["rag_indexed"])

            settings.hf_api_key = "hf-test"
            settings.chroma_api_key = "chroma-test"
            na = index_papers_for_rag({"topic": "RAG", "run_id": "r2", "papers_with_text": []})
            self.assertEqual(na["rag_status"], "skipped")
            self.assertEqual(na["branch_statuses"]["rag_indexing"], "not_applicable")
        finally:
            (
                settings.hf_api_key,
                settings.chroma_api_key,
                settings.cloudflare_account_id,
                settings.embedding_api_key,
                settings.vector_store,
            ) = orig

    def test_embed_texts_raises_instead_of_returning_zero_vectors(self) -> None:
        from llm.core.config import settings

        orig = (settings.hf_api_key, settings.cloudflare_account_id, settings.embedding_api_key)
        try:
            settings.cloudflare_account_id = ""
            settings.embedding_api_key = ""
            settings.hf_api_key = "hf-test"
            with patch("llm.rag.embeddings.requests.post", side_effect=RuntimeError("HF down")):
                with self.assertRaises(RuntimeError):
                    _embed_texts(["hello world"])
        finally:
            settings.hf_api_key, settings.cloudflare_account_id, settings.embedding_api_key = orig

    def test_cloudflare_embeddings_roundtrip_and_dim_guard(self) -> None:
        from llm.core.config import settings

        orig = (settings.cloudflare_account_id, settings.embedding_api_key, settings.embedding_dimension)
        try:
            settings.cloudflare_account_id = "acct-1"
            settings.embedding_api_key = "cf-key"
            settings.embedding_dimension = 3

            fake_resp = MagicMock()
            fake_resp.json.return_value = {"success": True, "result": {"data": [[0.1, 0.2, 0.3]]}}
            fake_resp.raise_for_status.return_value = None
            with patch("llm.rag.embeddings.requests.post", return_value=fake_resp) as mock_post:
                vecs = _embed_texts(["hello"])
                self.assertEqual(vecs, [[0.1, 0.2, 0.3]])
                self.assertIn("acct-1", mock_post.call_args.args[0])

            fake_resp.json.return_value = {"success": True, "result": {"data": [[0.1, 0.2]]}}
            with patch("llm.rag.embeddings.requests.post", return_value=fake_resp):
                with self.assertRaises(RuntimeError):
                    _embed_texts(["hello"])
        finally:
            settings.cloudflare_account_id, settings.embedding_api_key, settings.embedding_dimension = orig

    def test_pgvector_index_and_query_paths(self) -> None:
        from llm.rag.indexer import _index_chunks_pgvector

        fake_sb = MagicMock()
        fake_sb.rpc.return_value.execute.return_value.data = [
            {"title": "Paper 1", "section": "Abstract", "content": "RAG helps.", "similarity": 0.91}
        ]
        chunks = [{"paper_id": "p1", "title": "Paper 1", "section": "Abstract", "chunk_index": 0, "text": "RAG helps."}]
        with (
            patch("llm.rag.indexer._get_supabase_client", return_value=fake_sb),
            patch("llm.rag.indexer._embed_texts", return_value=[[0.1] * 384]),
        ):
            count = _index_chunks_pgvector("run_r1", chunks, run_id="r1", user_id="u1")
            self.assertEqual(count, 1)
            fake_sb.table.assert_called_with("rag_chunks")

        with (
            patch("llm.rag.query.active_vector_store", return_value="pgvector"),
            patch("llm.rag.query.embeddings_configured", return_value=True),
            patch("llm.rag.query._get_supabase_client", return_value=fake_sb),
            patch("llm.rag.query._embed_texts", return_value=[[0.1] * 384]),
            patch("llm.rag.query.get_jev_client") as mock_jev,
            patch("llm.rag.query.ChatGroq") as mock_llm,
        ):
            mock_jev.return_value.route_followup_intent.return_value = {"intent": "rag_lookup", "rewritten_query": "RAG"}
            mock_llm.return_value.invoke.return_value.content = "RAG helps [Paper 1, Abstract]."
            res = query_papers("RAG", "Does RAG help?", run_id="r1", collection_name="run_r1")
            self.assertEqual(len(res["sources"]), 1)
            self.assertEqual(res["sources"][0]["score"], 0.91)
            fake_sb.rpc.assert_called_with(
                "match_rag_chunks",
                {"p_collection_name": "run_r1", "p_query_embedding": [0.1] * 384, "p_match_count": 5},
            )

    def test_cache_key_is_namespaced_and_versioned(self) -> None:
        self.assertNotEqual(_make_key("api_responses", "x"), _make_key("parsed_texts", "x"))

    def test_supabase_cache_backend_roundtrip(self) -> None:
        fake_sb = MagicMock()
        fake_sb.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
            {"value": {"ok": True}, "expires_at": "2999-01-01T00:00:00+00:00"}
        ]
        c = Cache(backend="supabase")
        c._sb_client = fake_sb
        c.set("api_responses", {"ok": True}, "arxiv", "v2", "rag")
        self.assertEqual(c.get("api_responses", "arxiv", "v2", "rag"), {"ok": True})
        fake_sb.table.return_value.upsert.assert_called_once()


if __name__ == "__main__":
    unittest.main()
