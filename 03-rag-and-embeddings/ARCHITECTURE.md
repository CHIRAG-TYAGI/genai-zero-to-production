# How This App Works — Architecture & End-to-End Flow

This document explains the internal architecture, algorithms, concurrency safeguards, and end-to-end execution flow of the **Production Agentic RAG** application.

---

## 1. High-Level Split-Compute Design

The application is designed for lightweight laptops (no Docker, low local VRAM) by splitting **orchestration + storage** from **GPU model inference**:

- **Local Machine (CPU + Disk):**
  - `web_server.py` (FastAPI Web UI + SSE streaming + live log broker) or `agent.py` (Rich CLI)
  - `ingest.py` (`pymupdf` parser, chunker, SHA-256 deduplicator)
  - Embedded **Qdrant** local storage (`qdrant_data/`, hybrid `dense` Cosine + `sparse` IDF collection)
  - `mcp_server.py` (official Python `mcp` 2.x `MCPServer` over `stdio` for CLI/MCP clients)
- **Remote GPU Server (Free Google Colab T4 or Modal L4):**
  - `/v1/chat/completions` -> `qwen3:8b` via Ollama (tool calling + SSE streaming)
  - `/embed` -> `Qwen/Qwen3-Embedding-0.6B` (FP16, Matryoshka 1024-dim normalized vectors)
  - `/rerank` -> `Qwen/Qwen3-Reranker-0.6B` (FP16 cross-encoder scoring)
  - `/health` -> GPU VRAM and server readiness check

---

## 2. End-to-End Flows

### A. Document Upload & Ingestion Flow

```mermaid
flowchart LR
    A["PDF / MD / TXT File"] --> B["web_server.py /api/upload or ingest.py"]
    B --> C["SHA-256 Hash Check (file_sha256)"]
    C -->|"Hash already in Qdrant & !force"| D["Skip (Idempotent)"]
    C -->|"New or Modified"| E["Delete stale chunks for source"]
    E --> F["extract_pages (pymupdf) + chunk_text (1200 / 200 overlap)"]
    F --> G["Batch (16): Remote /embed (Qwen3-Embedding-0.6B, 1024d)"]
    F --> H["Local compute_sparse_vector (BM25 sublinear-TF, 65536 buckets)"]
    G --> I["Qdrant Upsert (uuid5 point IDs, dense Cosine + sparse IDF)"]
    H --> I
```

**Key details (`ingest.py` + `rag_core.py`):**
1. **Validation & Deduplication:** Supported extensions are `.pdf`, `.md`, `.txt` (upload endpoint enforces filename sanitization and a 50 MB limit). `file_sha256()` computes a streaming SHA-256 hash; unchanged files are skipped unless `force=True`.
2. **Stale Cleanup:** If a file was modified, existing Qdrant points matching `source == rel_name` are deleted before re-indexing.
3. **Boundary-Aware Chunking:** `chunk_text(chunk_size=1200, overlap=200)` splits near `\n\n` or `. ` after `chunk_size // 2` to avoid cutting sentences mid-thought.
4. **Deterministic Sparse Vectorizer (`compute_sparse_vector`):** Extracts lowercase tokens (`[a-zA-Z0-9_]{2,}`), computes sublinear term-frequency weights (`1.0 + ln(freq)`), hashes tokens via 4-byte `blake2b` modulo `65_536` buckets, and stores them in Qdrant with `Modifier.IDF`.
5. **Deterministic IDs:** Each chunk uses `uuid5(NAMESPACE_DNS, f"{doc_hash}:{page}:{chunk_index}")`.

---

### B. Hybrid Retrieval & Neural Reranking (`hybrid_rag_search`)

```mermaid
flowchart TD
    Q["Query String"] --> D["Remote /embed (is_query=True, prompt_name='query')"]
    Q --> S["Local compute_sparse_vector(query)"]
    D --> P["Qdrant Dual Prefetch (Top max(top_k*4, 20) each)"]
    S --> P
    P --> RRF["FusionQuery(Fusion.RRF) — Rank-based Merge"]
    RRF --> RR["Remote /rerank (Qwen3-Reranker-0.6B FP16, batch_size=8)"]
    RR --> OUT["Top-k Passages [Source | Page | Score]"]
```

**Why two stages?**
- **Stage 1 (RRF Hybrid):** Combines semantic similarity (`dense`) and exact keyword matching (`sparse` BM25/IDF) without needing score normalization across incompatible scales.
- **Stage 2 (Cross-Encoder Reranker):** `Qwen/Qwen3-Reranker-0.6B` evaluates `<Instruct> + <Query> + <Document>` jointly and scores `exp(log_softmax([no_logit, yes_logit])[:, 1])` on the top ~20 RRF candidates, giving high precision with low latency.

---

### C. Agentic Loop & Web UI Streaming Flow

```mermaid
sequenceDiagram
    participant U as Browser UI / CLI
    participant W as web_server.py / agent.py
    participant L as Remote GPU (qwen3:8b)
    participant Q as Local Qdrant + Reranker

    U->>W: POST /api/chat/stream (user query)
    loop Up to max 5 iterations
        W->>L: POST /v1/chat/completions (stream=True, tools=[rag_search, get_document_page, list_indexed_documents])
        L-->>W: SSE deltas (reasoning / content / tool_calls)
        W-->>U: Forward live SSE events (reasoning, token)
        alt Model requests tool_calls
            W->>Q: Execute rag_search / get_document_page / list_indexed_documents (under _qdrant_lock)
            Q-->>W: Top-k cited passages
            W-->>U: SSE tool_call & tool_result events
        else Final grounded answer
            W-->>U: SSE done event
        end
    end
```

**Why SSE streaming is mandatory (`chat_completions_stream`):**
- Cloudflare Quick Tunnels (`trycloudflare.com`) enforce a ~100s timeout on silent non-streaming HTTP responses (returning `HTTP 524`).
- Streaming `delta.reasoning`, `delta.content`, and chunked `delta.tool_calls` keeps bytes flowing every few milliseconds, preventing `524` timeouts and delivering real-time token/trace updates in the UI.

---

## 3. Web UI, Concurrency & Live Logs

### Qdrant File-Lock Safety (`_qdrant_lock`)
- Embedded `QdrantClient(path=...)` acquires an exclusive OS file lock on `qdrant_data/`.
- `web_server.py` serializes all Qdrant operations (`_read_local_inventory`, `_run_ingest_with_logs`, `_execute_tool_sync`) under an `asyncio.Lock` (`_qdrant_lock`) inside `asyncio.to_thread(...)`, always calling `qdrant.close()` in a `finally` block.
- This guarantees that uploading a PDF while the server is running never triggers `AlreadyAccessed` lock conflicts and never leaves orphaned Windows subprocesses.
- Meanwhile, `mcp_server.py` shares the exact same helpers from `rag_core.py` so `agent.py` (CLI) and external MCP clients continue working over `stdio`.

### Live Running Logs (`LogBroker`)
- `web_server.py` captures HTTP timings, file uploads, `ingest.py` stdout, `llm` latency, `mcp` tool execution durations, and `httpx` requests in an in-memory ring buffer (`maxlen=400`) and persists them to `logs/rag_app.log` (gitignored).
- The browser connects to `GET /api/logs/stream` via `EventSource` and displays `[ui]` click events alongside backend logs in the bottom **Live Running Logs** console.

---

## 4. Module Reference

| File | Role |
| :--- | :--- |
| [`rag_core.py`](./rag_core.py) | `Settings`, `ModalClient` (sync `/embed`, `/rerank`, async `chat_completions_stream`), `compute_sparse_vector`, Qdrant hybrid setup, and shared retrieval helpers (`hybrid_rag_search`, `fetch_document_page`, `list_collection_documents`). |
| [`ingest.py`](./ingest.py) | Recursive `.pdf`/`.md`/`.txt` ingestion, SHA-256 deduplication, stale cleanup, overlap chunking, and Qdrant batch upsert. |
| [`mcp_server.py`](./mcp_server.py) | Official `mcp` 2.x `MCPServer("prod-rag-mcp")` exposing `rag_search`, `get_document_page`, and `list_indexed_documents` over `stdio`. |
| [`agent.py`](./agent.py) | Rich CLI agent loop using `stdio_client` + `ClientSession` + `chat_completions_stream`. |
| [`web_server.py`](./web_server.py) | FastAPI server (`/`, `/api/health`, `/api/documents`, `/api/upload`, `/api/ingest`, `/api/document-page`, `/api/chat/stream`, `/api/logs`, `/api/logs/stream`). |
| [`static/`](./static/index.html) | Browser UI (`index.html`, `styles.css`, `app.js`): PDF drag-and-drop upload, live chat with MCP execution trace, clickable citation drawer, and Live Running Logs console. |
| [`kaggle_rag_server.ipynb`](./kaggle_rag_server.ipynb) | Free Kaggle T4 x2 server splitting Ollama `qwen3:8b` (GPU 0) and Embed/Rerank (GPU 1) with Cloudflare `--protocol http2` tunnel. |
| [`colab_rag_server.ipynb`](./colab_rag_server.ipynb) | 4-cell Free Google Colab T4 server exposing Ollama `qwen3:8b`, `Qwen3-Embedding-0.6B`, and `Qwen3-Reranker-0.6B` over Cloudflare tunnel. |
| [`modal_server.py`](./modal_server.py) | Optional serverless Modal `L4` GPU deployment (`scaledown_window=30`). |
