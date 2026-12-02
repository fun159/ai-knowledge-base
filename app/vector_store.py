"""Compatibility import for the old vector-store module.

New code should depend on the VectorIndex interface and construct the production
adapter through ``app.rag.runtime.create_knowledge_base``.
"""

from app.rag.adapters.chroma_index import ChromaVectorIndex

__all__ = ["ChromaVectorIndex"]
