# Production Agentic RAG (Hybrid Qdrant + MCP + Remote GPU)

A lightweight, production-structured **Agentic RAG** system designed to run locally on standard laptops (no Docker required) while offloading heavy LLM, embedding, and reranking inference to a remote GPU server—either **Free Google Colab (T4)** or **Modal (L4)**.

> **Demo & Security Note:** The included [`docs/sample_architecture.md`](./docs/sample_architecture.md) is a synthetic reference note. Never commit `.env`, real API keys, tunnel URLs, local vector databases (`qdrant_data/`), or personal/sensitive documents inside `docs/`.

---

## Architecture

1. **Local Hybrid Vector Store (`Qdrant` embedded, no Docker):**
   - **Dense vectors:** `Qwen/Qwen3-Embedding-0.6B` (1024-dim Cosine)
   - **Sparse vectors:** Deterministic sublinear-TF BM25/IDF (`compute_sparse_vector`)
   - **Fusion:** Qdrant `Prefetch` + `Fusion.RRF` merges dense and sparse candidates.
2. **Neural Reranking:** `Qwen/Qwen3-Reranker-0.6B` (FP16) scores the top RRF candidates and returns the top `k` passages.
3. **MCP Tool Server (`mcp` 2.x stdio):** Exposes `rag_search`, `get_document_page`, and `list_indexed_documents` via `MCPServer`.
4. **Streaming Agent Loop:** `agent.py` connects `qwen3:8b` (with SSE streaming to prevent proxy timeouts) to the local MCP server for grounded, source-cited answers.

---

## Repository Contents

| File | Purpose |
| :--- | :--- |
| [`ARCHITECTURE.md`](./ARCHITECTURE.md) | Detailed working guide, flow diagrams, algorithms, and module reference |
| [`web_server.py`](./web_server.py) | FastAPI Web UI server (PDF upload, SSE streaming chat, chunk inspector, live logs, `/flow` visualizer) |
| [`static/`](./static/index.html) | Browser Chat UI (`index.html`, `styles.css`, `app.js`) + Graphical Flow Visualizer (`flow.html`, `flow.css`, `flow.js`) |
| [`agent.py`](./agent.py) | Rich CLI agentic loop with SSE streaming and MCP tool calling |
| [`mcp_server.py`](./mcp_server.py) | Official `mcp` 2.x stdio server (`rag_search`, `get_document_page`, `list_indexed_documents`) |
| [`ingest.py`](./ingest.py) | PDF/MD/TXT parser (`pymupdf`), overlapping chunker, SHA-256 deduplication, and Qdrant indexer |
| [`rag_core.py`](./rag_core.py) | Settings loader, remote inference client (`ModalClient`), sparse vectorizer, and Qdrant helpers |
| [`kaggle_rag_server.ipynb`](./kaggle_rag_server.ipynb) | Free Kaggle T4 x2 server (30 GPU-hrs/week, `qwen3:8b` on GPU 0 + Embed/Rerank on GPU 1 + Cloudflare HTTP/2 tunnel) |
| [`colab_rag_server.ipynb`](./colab_rag_server.ipynb) | Free Google Colab T4 server (`qwen3:8b` via Ollama + Embeddings + Reranker + Cloudflare tunnel) |
| [`modal_server.py`](./modal_server.py) | Optional serverless Modal L4 GPU deployment script (`scaledown_window=30`) |
| [`docs/sample_architecture.md`](./docs/sample_architecture.md) | Sample synthetic reference document for smoke testing |
| [`.env.example`](./.env.example) | Template environment configuration (copy to `.env`) |
| [`requirements.txt`](./requirements.txt) | Python dependencies |

---

## Quick Start

Prerequisite: **Python 3.11+** (tested on Python 3.13).

### 1. Local Environment Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

*(On macOS/Linux, activate with `source .venv/bin/activate` and copy with `cp .env.example .env`.)*

### 2. Start the Remote GPU Inference Server

#### Option A: Free Kaggle GPU (`T4 x2`, 30 hrs/week) — Recommended Free Tier
1. Import [`kaggle_rag_server.ipynb`](./kaggle_rag_server.ipynb) into Kaggle Notebooks.
2. In Notebook **Settings**: set **Accelerator -> GPU T4 x2** and **Internet -> On**.
3. Set `SERVER_API_KEY` in Cell 4 (replacing `"change-me-in-kaggle-and-env"`).
4. Click **Run All** and paste the printed `https://xxxx.trycloudflare.com` URL + matching key into `.env`.

#### Option B: Free Google Colab (`T4` GPU)
1. Upload [`colab_rag_server.ipynb`](./colab_rag_server.ipynb) to Google Colab.
2. Select **Runtime -> Change runtime type -> T4 GPU**.
3. Set your own secret in `COLAB_API_KEY` (replacing the placeholder `"change-me-in-colab-and-env"`).
4. Run all cells and keep the final `cloudflared` tunnel cell running.
5. Paste the printed `https://xxxx.trycloudflare.com` URL and your matching secret into `.env`:
   ```env
   MODAL_BASE_URL=https://xxxx.trycloudflare.com
   MODAL_API_KEY=<your-secret-key>
   ```

#### Option C: Modal Serverless (`L4` GPU)
1. Authenticate and create a Modal secret:
   ```powershell
   modal setup
   modal secret create rag-api-secret MODAL_API_KEY="<your-secret-key>"
   ```
2. Pre-cache weights on CPU, then deploy:
   ```powershell
   modal run modal_server.py::download_models
   modal deploy modal_server.py
   ```
3. Paste the deployed Modal endpoint URL and your secret into `.env`.

### 3. Ingest Documents & Run the Agent

1. Place `.pdf`, `.md`, or `.txt` files inside `./docs/` (a sample file is already included).
2. Index documents into local Qdrant:
   ```powershell
   python ingest.py
   ```
3. Start the Web UI (recommended for PDF upload, live logs & flow map):
   ```powershell
   uvicorn web_server:app --host 127.0.0.1 --port 8080
   ```
   - **RAG Chat & PDF Testing Workspace:** `http://127.0.0.1:8080/`
   - **Graphical Architecture & Flow Visualizer:** `http://127.0.0.1:8080/flow`
4. Or start the interactive CLI:
   ```powershell
   python agent.py
   ```

---

## Change Log & Design Rationale (What Was Built & Why)

| Change / Milestone | Why It Was Added |
| :--- | :--- |
| **SSE Streaming (`rag_core.py`, `agent.py`)** | Cloudflare Quick Tunnels return `HTTP 524` if non-streaming LLM calls exceed ~100s during cold load or `<think>` reasoning; SSE keeps chunks flowing immediately. |
| **MCP `2.x` `input_schema` Fix (`agent.py`)** | Official `mcp` 2.x uses `tool.input_schema` (`snake_case`) instead of v1's `inputSchema`; handles both cleanly. |
| **FastAPI Web UI + Live Logs (`web_server.py`, `static/`)** | Enables browser drag-and-drop PDF upload, citation drawer, and real-time click-to-backend SSE logs (`logs/rag_app.log`). |
| **Lock-Safe In-Process Qdrant Helpers (`rag_core.py`, `mcp_server.py`, `web_server.py`)** | Embedded Qdrant holds an exclusive `.lock` on `qdrant_data/`, and Windows Python `.venv` wrappers could leave orphaned `mcp_server.py` child processes holding the lock. Shared helpers under `_qdrant_lock` + `finally: qdrant.close()` prevent lock conflicts while keeping `mcp_server.py` intact for CLI/MCP hosts. |
| **Chunking & Rerank Inspector (`rag_core.py`, `web_server.py`, `static/app.js`)** | Lets you inspect exact `1200/200` chunks per PDF (`/api/document-chunks`), BM25 tokens, Dense vs Sparse hits, and Before/After Reranker decisions (`KEPT` vs `DROPPED`) per query. |
| **Kaggle `T4 x2` Notebook + 15-Min Auto-Shutdown (`kaggle_rag_server.ipynb`, `colab_rag_server.ipynb`)** | Splits `qwen3:8b` onto GPU 0 and Embedding/Reranker onto GPU 1 (zero card required), uses `--protocol http2` to prevent QUIC hangs, and shuts down after 15 minutes without real inference (`/health` polling ignored) to protect weekly GPU quota. |
| **Graphical Flow Visualizer (`/flow`, `static/flow.*`)** | Interactive pan/zoom architecture diagram with Node Inspector, step-by-step animation, and JSON Trace Replay (integrated into `main`). |
| **Strict `.gitignore` Hygiene** | Blocks `.env`, `.env.*` (`!.env.example`), `docs/*` (`!docs/sample_architecture.md`), `qdrant_data/`, `logs/`, `.venv/`, and `.idea/` so uploaded PDFs, secrets, and local caches are never committed. |

---

## License

No license file is currently included. Public visibility lets others view the repository, while reuse and redistribution terms are not yet specified.
