"""Document ingestion pipeline: parse PDF/MD/TXT, chunk, vectorize via Modal, store in Qdrant."""

from __future__ import annotations

import argparse
import hashlib
import uuid
from pathlib import Path

import pymupdf
from qdrant_client import models

from rag_core import (
    ModalClient,
    compute_sparse_vector,
    ensure_hybrid_collection,
    get_qdrant_client,
    load_settings,
)

SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}


def file_sha256(path: Path) -> str:
    """Compute SHA-256 hash of a file for deduplication."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65_536), b""):
            h.update(block)
    return h.hexdigest()


def extract_pages(path: Path) -> list[tuple[int, str]]:
    """Extract (page_number, text) pairs from PDF, Markdown, or plain text."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        pages: list[tuple[int, str]] = []
        with pymupdf.open(path) as doc:
            for idx, page in enumerate(doc, start=1):
                text = page.get_text("text").strip()
                if text:
                    pages.append((idx, text))
        return pages

    content = path.read_text(encoding="utf-8", errors="replace").strip()
    return [(1, content)] if content else []


def chunk_text(text: str, chunk_size: int = 1200, overlap: int = 200) -> list[str]:
    """Split text into overlapping chunks preferring paragraph/sentence boundaries."""
    cleaned = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if len(cleaned) <= chunk_size:
        return [cleaned] if cleaned else []

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + chunk_size, len(cleaned))
        if end < len(cleaned):
            split_at = max(
                cleaned.rfind("\n\n", start + chunk_size // 2, end),
                cleaned.rfind(". ", start + chunk_size // 2, end),
            )
            if split_at != -1:
                end = split_at + 1
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


def is_hash_indexed(client, collection: str, doc_hash: str) -> bool:
    """Return True if chunks for this exact file hash already exist in Qdrant."""
    records, _ = client.scroll(
        collection_name=collection,
        scroll_filter=models.Filter(
            must=[models.FieldCondition(key="doc_hash", match=models.MatchValue(value=doc_hash))]
        ),
        limit=1,
        with_payload=False,
        with_vectors=False,
    )
    return len(records) > 0


def ingest_directory(force: bool = False, batch_size: int = 16) -> None:
    """Index all supported documents under DOCS_DIR into local Qdrant."""
    settings = load_settings()
    docs_dir = Path(settings.docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
    if not files:
        print(f"No .pdf, .md, or .txt files found in {docs_dir}. Add files and re-run.")
        return

    modal_client = ModalClient(settings)
    qdrant = get_qdrant_client(settings)
    try:
        ensure_hybrid_collection(qdrant, settings)

        total_chunks = 0
        for file_path in files:
            rel_name = str(file_path.relative_to(docs_dir)).replace("\\", "/")
            doc_hash = file_sha256(file_path)

            if not force and is_hash_indexed(qdrant, settings.collection_name, doc_hash):
                print(f"[SKIP] {rel_name} (unchanged)")
                continue

            # Remove stale chunks for updated files with the same name
            qdrant.delete(
                collection_name=settings.collection_name,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[models.FieldCondition(key="source", match=models.MatchValue(value=rel_name))]
                    )
                ),
            )

            chunk_records: list[dict] = []
            for page_no, page_text in extract_pages(file_path):
                for chunk_idx, chunk in enumerate(chunk_text(page_text)):
                    chunk_records.append(
                        {
                            "source": rel_name,
                            "page": page_no,
                            "chunk_index": chunk_idx,
                            "doc_hash": doc_hash,
                            "text": chunk,
                        }
                    )

            if not chunk_records:
                print(f"[EMPTY] {rel_name}")
                continue

            points: list[models.PointStruct] = []
            for start in range(0, len(chunk_records), batch_size):
                batch = chunk_records[start : start + batch_size]
                dense_vecs = modal_client.embed([item["text"] for item in batch], is_query=False)
                for item, dense_vec in zip(batch, dense_vecs):
                    point_id = str(
                        uuid.uuid5(
                            uuid.NAMESPACE_DNS,
                            f"{item['doc_hash']}:{item['page']}:{item['chunk_index']}",
                        )
                    )
                    points.append(
                        models.PointStruct(
                            id=point_id,
                            vector={
                                "dense": dense_vec,
                                "sparse": compute_sparse_vector(item["text"]),
                            },
                            payload=item,
                        )
                    )

            qdrant.upsert(collection_name=settings.collection_name, points=points)
            total_chunks += len(points)
            print(f"[INDEXED] {rel_name} -> {len(points)} chunks")

        print(f"Done! Newly indexed chunks: {total_chunks}")
    finally:
        qdrant.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest documents into hybrid Qdrant store.")
    parser.add_argument("--force", action="store_true", help="Re-index even if hash matches.")
    args = parser.parse_args()
    ingest_directory(force=args.force)
