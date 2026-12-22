"""Shared configuration, Modal gateway client, sparse BM25 vectorizer, and Qdrant helpers."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import load_dotenv
from qdrant_client import QdrantClient, models

load_dotenv(Path(__file__).parent / ".env")

SPARSE_BUCKETS = 65_536
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}")


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables or .env."""

    modal_base_url: str
    modal_api_key: str
    qdrant_path: str
    docs_dir: str
    collection_name: str
    llm_model: str
    embed_dim: int


def load_settings() -> Settings:
    """Load application settings with safe defaults on E: drive."""
    base_dir = Path(__file__).parent
    return Settings(
        modal_base_url=os.environ.get("MODAL_BASE_URL", "").rstrip("/"),
        modal_api_key=os.environ.get("MODAL_API_KEY", ""),
        qdrant_path=os.environ.get("QDRANT_PATH", str(base_dir / "qdrant_data")),
        docs_dir=os.environ.get("DOCS_DIR", str(base_dir / "docs")),
        collection_name=os.environ.get("QDRANT_COLLECTION", "prod_rag_docs"),
        llm_model=os.environ.get("LLM_MODEL", "qwen3:8b"),
        embed_dim=int(os.environ.get("EMBED_DIM", "1024")),
    )


def compute_sparse_vector(text: str) -> models.SparseVector:
    """Build a deterministic sublinear-TF sparse vector for Qdrant IDF BM25 fusion."""
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return models.SparseVector(indices=[], values=[])

    counts = Counter(tokens)
    bucket_weights: dict[int, float] = {}
    for token, freq in counts.items():
        # Stable 32-bit hash mapped into fixed sparse dimension space
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
        idx = int.from_bytes(digest, "little") % SPARSE_BUCKETS
        weight = 1.0 + math.log(freq)
        bucket_weights[idx] = bucket_weights.get(idx, 0.0) + weight

    sorted_items = sorted(bucket_weights.items())
    return models.SparseVector(
        indices=[idx for idx, _ in sorted_items],
        values=[val for _, val in sorted_items],
    )


def get_qdrant_client(settings: Settings) -> QdrantClient:
    """Open local Qdrant database without Docker."""
    Path(settings.qdrant_path).mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=settings.qdrant_path)


def ensure_hybrid_collection(client: QdrantClient, settings: Settings) -> None:
    """Create hybrid dense + IDF-sparse Qdrant collection if missing."""
    if client.collection_exists(settings.collection_name):
        return
    client.create_collection(
        collection_name=settings.collection_name,
        vectors_config={
            "dense": models.VectorParams(
                size=settings.embed_dim,
                distance=models.Distance.COSINE,
            )
        },
        sparse_vectors_config={
            "sparse": models.SparseVectorParams(
                modifier=models.Modifier.IDF,
            )
        },
    )


def explain_sparse_tokens(text: str) -> list[dict]:
    """Return tokenized BM25 terms, sublinear TF weights, and hash buckets for inspection."""
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return []
    counts = Counter(tokens)
    details = []
    for token, freq in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
        idx = int.from_bytes(digest, "little") % SPARSE_BUCKETS
        weight = 1.0 + math.log(freq)
        details.append({"token": token, "tf": freq, "weight": round(weight, 3), "bucket": idx})
    return sorted(details, key=lambda item: item["weight"], reverse=True)


def _format_candidate(point, rank: int) -> dict:
    """Summarize a Qdrant ScoredPoint for UI diagnostics."""
    payload = point.payload or {}
    text = payload.get("text", "")
    return {
        "rank": rank,
        "source": payload.get("source", "unknown"),
        "page": payload.get("page", 1),
        "chunk_index": payload.get("chunk_index", 0),
        "score": round(float(point.score), 4) if point.score is not None else 0.0,
        "snippet": text[:160].replace("\n", " "),
    }


def hybrid_rag_search_with_trace(
    qdrant: QdrantClient,
    settings: Settings,
    modal_client: "ModalClient",
    query: str,
    top_k: int = 5,
    source_filter: str | None = None,
) -> tuple[str, dict]:
    """Run hybrid dense + sparse RRF retrieval + reranking and return full step trace."""
    top_k = max(1, min(top_k, 10))
    t0 = time.perf_counter()
    dense_query = modal_client.embed([query], is_query=True)[0]
    embed_ms = round((time.perf_counter() - t0) * 1000)

    sparse_query = compute_sparse_vector(query)
    sparse_tokens = explain_sparse_tokens(query)

    q_filter = None
    if source_filter:
        q_filter = models.Filter(
            must=[models.FieldCondition(key="source", match=models.MatchValue(value=source_filter))]
        )

    prefetch_limit = max(top_k * 4, 20)
    t1 = time.perf_counter()
    dense_probe = qdrant.query_points(
        collection_name=settings.collection_name,
        query=dense_query,
        using="dense",
        query_filter=q_filter,
        limit=5,
        with_payload=True,
    ).points
    sparse_probe = qdrant.query_points(
        collection_name=settings.collection_name,
        query=sparse_query,
        using="sparse",
        query_filter=q_filter,
        limit=5,
        with_payload=True,
    ).points
    results = qdrant.query_points(
        collection_name=settings.collection_name,
        prefetch=[
            models.Prefetch(query=dense_query, using="dense", filter=q_filter, limit=prefetch_limit),
            models.Prefetch(query=sparse_query, using="sparse", filter=q_filter, limit=prefetch_limit),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=prefetch_limit,
        with_payload=True,
    )
    qdrant_ms = round((time.perf_counter() - t1) * 1000)

    points = results.points
    trace: dict = {
        "query": query,
        "top_k": top_k,
        "source_filter": source_filter,
        "prefetch_limit": prefetch_limit,
        "sparse_tokens": sparse_tokens[:15],
        "dense_top": [_format_candidate(p, idx + 1) for idx, p in enumerate(dense_probe)],
        "sparse_top": [_format_candidate(p, idx + 1) for idx, p in enumerate(sparse_probe)],
        "rrf_count": len(points),
        "rerank_executed": False,
        "rerank_model": "Qwen/Qwen3-Reranker-0.6B",
        "rerank_reason": "",
        "rerank_table": [],
        "timings_ms": {"embed": embed_ms, "qdrant_rrf": qdrant_ms, "rerank": 0},
    }

    if not points:
        trace["rerank_reason"] = "Skipped reranking because Qdrant RRF returned 0 matching candidates."
        return "No matching documents found in the knowledge base.", trace

    candidate_texts = [p.payload["text"] for p in points]
    t2 = time.perf_counter()
    # Score all RRF candidates so the UI can show both kept top-k and dropped passages.
    reranked_all = modal_client.rerank(
        query=query,
        documents=candidate_texts,
        top_k=len(candidate_texts),
    )
    rerank_ms = round((time.perf_counter() - t2) * 1000)

    trace["rerank_executed"] = True
    trace["timings_ms"]["rerank"] = rerank_ms
    trace["rerank_reason"] = (
        f"Reranked all {len(candidate_texts)} RRF candidates with Qwen3-Reranker-0.6B "
        f"(yes/no log_softmax); kept top {min(top_k, len(reranked_all))} and dropped "
        f"{max(0, len(reranked_all) - top_k)}."
    )

    rerank_table = []
    formatted: list[str] = []
    for final_rank, item in enumerate(reranked_all, start=1):
        rrf_idx = item["index"]
        payload = points[rrf_idx].payload
        kept = final_rank <= top_k
        rerank_table.append(
            {
                "final_rank": final_rank,
                "rrf_rank": rrf_idx + 1,
                "source": payload["source"],
                "page": payload["page"],
                "chunk_index": payload["chunk_index"],
                "rerank_score": round(float(item["score"]), 4),
                "kept": kept,
                "snippet": payload["text"][:160].replace("\n", " "),
            }
        )
        if kept:
            formatted.append(
                f"[Source: {payload['source']} | Page: {payload['page']} | Score: {item['score']:.3f}]\n"
                f"{payload['text']}"
            )

    trace["rerank_table"] = rerank_table
    return "\n\n---\n\n".join(formatted), trace


def hybrid_rag_search(
    qdrant: QdrantClient,
    settings: Settings,
    modal_client: "ModalClient",
    query: str,
    top_k: int = 5,
    source_filter: str | None = None,
) -> str:
    """Run hybrid dense + sparse RRF retrieval and neural reranking."""
    text, _ = hybrid_rag_search_with_trace(
        qdrant=qdrant,
        settings=settings,
        modal_client=modal_client,
        query=query,
        top_k=top_k,
        source_filter=source_filter,
    )
    return text


def fetch_document_page(
    qdrant: QdrantClient,
    settings: Settings,
    source: str,
    page: int,
) -> str:
    """Fetch all indexed chunks for a specific document and page number."""
    records, _ = qdrant.scroll(
        collection_name=settings.collection_name,
        scroll_filter=models.Filter(
            must=[
                models.FieldCondition(key="source", match=models.MatchValue(value=source)),
                models.FieldCondition(key="page", match=models.MatchValue(value=page)),
            ]
        ),
        limit=50,
        with_payload=True,
        with_vectors=False,
    )
    if not records:
        return f"No content found for source='{source}' at page={page}."

    ordered = sorted(records, key=lambda r: r.payload.get("chunk_index", 0))
    body = "\n\n".join(r.payload["text"] for r in ordered)
    return f"[Document: {source} | Page: {page}]\n{body}"


def list_collection_documents(qdrant: QdrantClient, settings: Settings) -> str:
    """List all documents currently indexed in the local Qdrant vector store."""
    counts: dict[str, int] = {}
    offset = None
    while True:
        records, next_offset = qdrant.scroll(
            collection_name=settings.collection_name,
            limit=200,
            offset=offset,
            with_payload=["source"],
            with_vectors=False,
        )
        for rec in records:
            src = rec.payload.get("source", "unknown")
            counts[src] = counts.get(src, 0) + 1
        if next_offset is None:
            break
        offset = next_offset

    if not counts:
        return "Knowledge base is currently empty. Run ingest.py to index documents."

    lines = [f"- {src} ({cnt} chunks)" for src, cnt in sorted(counts.items())]
    return "Indexed documents:\n" + "\n".join(lines)


class ModalClient:
    """HTTP client for Modal GPU inference endpoints (/embed, /rerank, /v1/chat/completions)."""

    def __init__(self, settings: Settings, timeout: float = 180.0):
        if not settings.modal_base_url or "YOUR_WORKSPACE" in settings.modal_base_url:
            raise ValueError(
                "MODAL_BASE_URL is not configured. Copy .env.example to .env and set your Modal URL."
            )
        self.base_url = settings.modal_base_url
        self.headers = {
            "x-api-key": settings.modal_api_key,
            "Content-Type": "application/json",
        }
        self.timeout = timeout
        self.embed_dim = settings.embed_dim

    def embed(self, texts: list[str], is_query: bool = False) -> list[list[float]]:
        """Generate dense embeddings via Modal GPU."""
        payload = {"texts": texts, "is_query": is_query, "dimensions": self.embed_dim}
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/embed", headers=self.headers, json=payload)
            resp.raise_for_status()
            return resp.json()["embeddings"]

    def rerank(self, query: str, documents: list[str], top_k: int = 5) -> list[dict]:
        """Score and rerank candidate passages via Qwen3-Reranker on Modal GPU."""
        payload = {"query": query, "documents": documents, "top_k": top_k}
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/rerank", headers=self.headers, json=payload)
            resp.raise_for_status()
            return resp.json()["results"]

    async def chat_completions(self, payload: dict) -> dict:
        """Call OpenAI-compatible chat/tool-calling endpoint asynchronously."""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/v1/chat/completions",
                headers=self.headers,
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    async def chat_completions_stream(
        self,
        payload: dict,
        on_content: Callable[[str], None] | None = None,
        on_reasoning: Callable[[str], None] | None = None,
    ) -> dict:
        """Stream OpenAI-compatible SSE chunks to avoid proxy 524 timeouts and reassemble message."""
        stream_payload = {**payload, "stream": True}
        role = "assistant"
        content_parts: list[str] = []
        tool_calls_by_idx: dict[int, dict] = {}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/v1/chat/completions",
                headers=self.headers,
                json=stream_payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    chunk = json.loads(data_str)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("role"):
                        role = delta["role"]
                    if delta.get("reasoning") and on_reasoning:
                        on_reasoning(delta["reasoning"])
                    if delta.get("content"):
                        content_parts.append(delta["content"])
                        if on_content:
                            on_content(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        entry = tool_calls_by_idx.setdefault(
                            idx,
                            {
                                "id": tc.get("id") or f"call_{idx}",
                                "type": tc.get("type") or "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if tc.get("id"):
                            entry["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            entry["function"]["arguments"] += fn["arguments"]

        message: dict = {"role": role, "content": "".join(content_parts)}
        if tool_calls_by_idx:
            message["tool_calls"] = [tool_calls_by_idx[i] for i in sorted(tool_calls_by_idx)]
        return {"choices": [{"message": message}]}
