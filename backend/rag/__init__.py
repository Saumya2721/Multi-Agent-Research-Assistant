"""RAG pipeline package (indexing and querying)."""
from backend.rag.indexer import index_papers_for_rag, get_or_create_collection
from backend.rag.query import query_papers

__all__ = ["index_papers_for_rag", "get_or_create_collection", "query_papers"]
