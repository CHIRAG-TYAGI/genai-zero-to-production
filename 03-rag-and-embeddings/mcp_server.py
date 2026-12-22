"""Official MCP Server exposing hybrid Qdrant RAG + reranking tools."""

from __future__ import annotations

import atexit

from mcp.server.mcpserver import MCPServer

from rag_core import (
    ModalClient,
    ensure_hybrid_collection,
    fetch_document_page,
    get_qdrant_client,
    hybrid_rag_search,
    list_collection_documents,
    load_settings,
)

mcp = MCPServer("prod-rag-mcp")
_settings = load_settings()
_qdrant = get_qdrant_client(_settings)
atexit.register(_qdrant.close)
ensure_hybrid_collection(_qdrant, _settings)
_modal: ModalClient | None = None


def _get_modal() -> ModalClient:
    """Lazily construct ModalClient so non-GPU tools work even before .env is set."""
    global _modal
    if _modal is None:
        _modal = ModalClient(_settings)
    return _modal


@mcp.tool()
def rag_search(query: str, top_k: int = 5, source_filter: str | None = None) -> str:
    """Search the knowledge base using hybrid dense + BM25 search and neural reranking.

    Args:
        query: Specific search query to retrieve relevant passages.
        top_k: Number of top reranked passages to return (1-10).
        source_filter: Optional exact document relative path to restrict search.
    """
    return hybrid_rag_search(
        qdrant=_qdrant,
        settings=_settings,
        modal_client=_get_modal(),
        query=query,
        top_k=top_k,
        source_filter=source_filter,
    )


@mcp.tool()
def get_document_page(source: str, page: int) -> str:
    """Fetch all indexed chunks for a specific document and page number."""
    return fetch_document_page(qdrant=_qdrant, settings=_settings, source=source, page=page)


@mcp.tool()
def list_indexed_documents() -> str:
    """List all documents currently indexed in the local Qdrant vector store."""
    return list_collection_documents(qdrant=_qdrant, settings=_settings)


if __name__ == "__main__":
    mcp.run(transport="stdio")
