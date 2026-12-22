# Production RAG Reference Architecture Notes

## Core Retrieval Pipeline
1. Hybrid Retrieval combines dense semantic vectors (Qwen3-Embedding-0.6B) with sparse BM25/IDF keyword vectors stored in Qdrant.
2. Reciprocal Rank Fusion (RRF) merges the top 20 dense and top 20 sparse candidates without needing manual score normalization.
3. Cross-encoding Reranking uses Qwen3-Reranker-0.6B to score the top 20 candidates and select the top 5 passages before generation.

## MCP Integration & Cost Guardrails
- The local MCP server exposes `rag_search`, `get_document_page`, and `list_indexed_documents` over stdio.
- Modal GPU workers scale to zero after 30 seconds of inactivity (`min_containers=0`, `scaledown_window=30`).
- Always configure a `$0` Spend Limit in Modal Billing when testing with free starter credits.
