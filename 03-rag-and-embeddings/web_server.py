"""FastAPI Web UI server for Production Agentic RAG (PDF Upload + SSE Streaming + Live Logs)."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from qdrant_client import models

from agent import SYSTEM_PROMPT
from ingest import SUPPORTED_EXTENSIONS, ingest_directory
from rag_core import (
    ModalClient,
    ensure_hybrid_collection,
    explain_sparse_tokens,
    fetch_document_page,
    get_qdrant_client,
    hybrid_rag_search_with_trace,
    list_collection_documents,
    load_settings,
)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
LOGS_DIR = BASE_DIR / "logs"
LOG_FILE = LOGS_DIR / "rag_app.log"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB per file

OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "rag_search",
            "description": "Search the knowledge base using hybrid dense + BM25 search and neural reranking.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Specific search query to retrieve relevant passages."},
                    "top_k": {"type": "integer", "default": 5, "description": "Number of top reranked passages (1-10)."},
                    "source_filter": {"type": ["string", "null"], "default": None, "description": "Optional exact document relative path."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_document_page",
            "description": "Fetch all indexed chunks for a specific document and page number.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "page": {"type": "integer"},
                },
                "required": ["source", "page"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_indexed_documents",
            "description": "List all documents currently indexed in the local Qdrant vector store.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


class LogBroker:
    """Thread-safe in-memory + file log broker with SSE pub/sub."""

    def __init__(self, log_path: Path, maxlen: int = 400) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._buffer: deque[dict] = deque(maxlen=maxlen)
        self._subscribers: set[asyncio.Queue[dict]] = set()
        self._seq = 0
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind main asyncio loop for cross-thread log broadcasts."""
        self._loop = loop

    def emit(self, source: str, message: str, level: str = "INFO") -> dict:
        """Append a log entry, persist to disk, and notify live SSE listeners."""
        self._seq += 1
        now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        entry = {
            "id": self._seq,
            "ts": now,
            "level": level,
            "source": source,
            "message": message,
        }
        self._buffer.append(entry)
        line = f"[{now}] [{level}] [{source}] {message}\n"
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(line)

        if self._loop and not self._loop.is_closed():
            for q in list(self._subscribers):
                self._loop.call_soon_threadsafe(self._safe_put, q, entry)
        return entry

    @staticmethod
    def _safe_put(q: asyncio.Queue[dict], entry: dict) -> None:
        with contextlib.suppress(asyncio.QueueFull):
            q.put_nowait(entry)

    def recent(self, limit: int = 150) -> list[dict]:
        """Return up to `limit` most recent log entries."""
        items = list(self._buffer)
        return items[-limit:]

    def clear(self) -> None:
        """Clear the in-memory log view buffer."""
        self._buffer.clear()

    def subscribe(self) -> asyncio.Queue[dict]:
        """Register a subscriber queue for live SSE logs."""
        q: asyncio.Queue[dict] = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict]) -> None:
        """Remove a subscriber queue."""
        self._subscribers.discard(q)


class _BrokerLoggingHandler(logging.Handler):
    """Forward selected Python/httpx logs into LogBroker."""

    def __init__(self, broker: LogBroker) -> None:
        super().__init__()
        self.broker = broker

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        if any(skip in msg for skip in ("/api/logs", "/static/", "/api/health")):
            return
        src = "httpx" if record.name.startswith("httpx") else record.name.split(".")[0]
        self.broker.emit(src, msg, level=record.levelname)


log_broker = LogBroker(LOG_FILE)
_httpx_logger = logging.getLogger("httpx")
_httpx_logger.setLevel(logging.INFO)
if not any(isinstance(h, _BrokerLoggingHandler) for h in _httpx_logger.handlers):
    _handler = _BrokerLoggingHandler(log_broker)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _httpx_logger.addHandler(_handler)

app = FastAPI(title="Production Agentic RAG Web UI")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Embedded Qdrant uses a single-process file lock; serialize Qdrant access safely.
_qdrant_lock = asyncio.Lock()


@app.on_event("startup")
async def _on_startup() -> None:
    log_broker.bind_loop(asyncio.get_running_loop())
    log_broker.emit("server", f"Web UI started. Log file: {LOG_FILE}")


@app.middleware("http")
async def _request_logger(request: Request, call_next):
    path = request.url.path
    skip_noise = path.startswith("/static/") or path in {"/api/logs", "/api/logs/stream", "/api/health"}
    t0 = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - t0) * 1000)
    if not skip_noise:
        log_broker.emit("http", f"{request.method} {path} -> {response.status_code} ({elapsed_ms} ms)")
    return response


class ChatRequest(BaseModel):
    """Payload for streaming chat requests."""

    message: str
    history: list[dict] = []


class IngestRequest(BaseModel):
    """Payload for manual re-indexing."""

    force: bool = False


def _sse(event: dict) -> str:
    """Serialize a dict as a single SSE data frame."""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _run_ingest_with_logs(force: bool) -> None:
    """Run ingest_directory while forwarding its stdout lines to LogBroker."""
    buf = io.StringIO()
    log_broker.emit("ingest", f"Starting ingestion (force={force})...")
    t0 = time.perf_counter()
    with contextlib.redirect_stdout(buf):
        ingest_directory(force=force)
    for line in buf.getvalue().splitlines():
        if line.strip():
            log_broker.emit("ingest", line.strip())
    elapsed_ms = round((time.perf_counter() - t0) * 1000)
    log_broker.emit("ingest", f"Ingestion finished in {elapsed_ms} ms")


def _read_local_inventory() -> tuple[int, list[dict]]:
    """Read docs folder files and Qdrant chunk counts synchronously."""
    settings = load_settings()
    docs_dir = Path(settings.docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(
        p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    chunk_counts: dict[str, int] = {}
    qdrant = get_qdrant_client(settings)
    try:
        ensure_hybrid_collection(qdrant, settings)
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
                src = (rec.payload or {}).get("source", "unknown")
                chunk_counts[src] = chunk_counts.get(src, 0) + 1
            if next_offset is None:
                break
            offset = next_offset
    finally:
        qdrant.close()

    total_chunks = sum(chunk_counts.values())
    items = []
    seen = set()
    for path in files:
        rel = str(path.relative_to(docs_dir)).replace("\\", "/")
        seen.add(rel)
        items.append(
            {
                "source": rel,
                "size_kb": round(path.stat().st_size / 1024, 1),
                "chunks": chunk_counts.get(rel, 0),
                "indexed": rel in chunk_counts,
            }
        )
    for src, cnt in sorted(chunk_counts.items()):
        if src not in seen:
            items.append({"source": src, "size_kb": 0.0, "chunks": cnt, "indexed": True})

    return total_chunks, items


def _read_document_chunks_sync(source: str) -> dict:
    """Return every indexed chunk and chunking metadata for a given document."""
    settings = load_settings()
    qdrant = get_qdrant_client(settings)
    try:
        ensure_hybrid_collection(qdrant, settings)
        all_records = []
        offset = None
        while True:
            records, next_offset = qdrant.scroll(
                collection_name=settings.collection_name,
                scroll_filter=models.Filter(
                    must=[models.FieldCondition(key="source", match=models.MatchValue(value=source))]
                ),
                limit=200,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            all_records.extend(records)
            if next_offset is None:
                break
            offset = next_offset
    finally:
        qdrant.close()

    ordered = sorted(
        all_records,
        key=lambda r: (
            int((r.payload or {}).get("page", 1)),
            int((r.payload or {}).get("chunk_index", 0)),
        ),
    )
    doc_hash = (ordered[0].payload or {}).get("doc_hash", "") if ordered else ""
    chunks = []
    for rec in ordered:
        payload = rec.payload or {}
        text = payload.get("text", "")
        sparse_details = explain_sparse_tokens(text)
        chunks.append(
            {
                "page": payload.get("page", 1),
                "chunk_index": payload.get("chunk_index", 0),
                "char_len": len(text),
                "sparse_unique_tokens": len(sparse_details),
                "top_sparse_tokens": sparse_details[:8],
                "text": text,
            }
        )

    return {
        "source": source,
        "doc_hash": doc_hash,
        "total_chunks": len(chunks),
        "chunking_config": {
            "chunk_size": 1200,
            "overlap": 200,
            "boundary_priority": "Paragraph (\\n\\n) -> Sentence (. ) -> Hard limit (1200 chars)",
            "dedup_method": "SHA-256 file hash + deterministic uuid5(doc_hash:page:chunk_index)",
            "vectors": [
                "dense: Qwen/Qwen3-Embedding-0.6B (1024-dim Cosine)",
                "sparse: Sublinear-TF BM25 (1 + ln(tf)), 65536 blake2b buckets + Qdrant IDF",
            ],
        },
        "chunks": chunks,
    }


def _execute_tool_sync(fn_name: str, args: dict) -> tuple[str, dict | None]:
    """Execute one RAG tool cleanly in-process and close Qdrant immediately."""
    settings = load_settings()
    qdrant = get_qdrant_client(settings)
    try:
        ensure_hybrid_collection(qdrant, settings)
        if fn_name == "rag_search":
            return hybrid_rag_search_with_trace(
                qdrant=qdrant,
                settings=settings,
                modal_client=ModalClient(settings),
                query=str(args.get("query", "")),
                top_k=int(args.get("top_k", 5)),
                source_filter=args.get("source_filter"),
            )
        if fn_name == "get_document_page":
            return (
                fetch_document_page(
                    qdrant=qdrant,
                    settings=settings,
                    source=str(args.get("source", "")),
                    page=int(args.get("page", 1)),
                ),
                None,
            )
        if fn_name == "list_indexed_documents":
            return list_collection_documents(qdrant=qdrant, settings=settings), None
        return f"Unknown tool: {fn_name}", None
    finally:
        qdrant.close()


@app.get("/")
def serve_ui():
    """Serve the single-page RAG testing workspace."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/flow")
def serve_flow_ui():
    """Serve the interactive graphical RAG flow & architecture visualizer."""
    return FileResponse(STATIC_DIR / "flow.html")


@app.get("/api/logs")
def api_logs(limit: int = Query(150, ge=1, le=400)):
    """Fetch recent structured application logs."""
    return {"logs": log_broker.recent(limit=limit), "log_file": str(LOG_FILE)}


@app.post("/api/logs/clear")
def api_logs_clear():
    """Clear the in-memory log buffer."""
    log_broker.clear()
    log_broker.emit("server", "Log buffer cleared from UI.")
    return {"ok": True}


@app.get("/api/logs/stream")
async def api_logs_stream():
    """Stream live log entries over SSE."""
    q = log_broker.subscribe()

    async def gen():
        try:
            for item in log_broker.recent(limit=80):
                yield _sse(item)
            while True:
                try:
                    entry = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield _sse(entry)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            log_broker.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/health")
async def api_health():
    """Check both remote GPU inference server and local Qdrant vector store."""
    settings = load_settings()
    remote_ok = False
    remote_info: dict = {}
    remote_error = ""

    if settings.modal_base_url:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(f"{settings.modal_base_url}/health")
                resp.raise_for_status()
                remote_info = resp.json()
                remote_ok = remote_info.get("status") == "ok"
        except Exception as exc:
            remote_error = str(exc)
    else:
        remote_error = "MODAL_BASE_URL is not configured in .env"

    async with _qdrant_lock:
        total_chunks, docs = await asyncio.to_thread(_read_local_inventory)

    return {
        "remote_ok": remote_ok,
        "remote_info": remote_info,
        "remote_error": remote_error,
        "llm_model": settings.llm_model,
        "collection": settings.collection_name,
        "total_chunks": total_chunks,
        "documents_count": len(docs),
    }


@app.get("/api/documents")
async def api_documents():
    """Return all docs in DOCS_DIR along with Qdrant chunk counts."""
    async with _qdrant_lock:
        total_chunks, docs = await asyncio.to_thread(_read_local_inventory)
    return {"total_chunks": total_chunks, "documents": docs}


@app.post("/api/upload")
async def api_upload(
    files: list[UploadFile] = File(...),
    force: bool = Form(False),
):
    """Upload PDF/MD/TXT files safely to DOCS_DIR and vectorize into Qdrant."""
    settings = load_settings()
    docs_dir = Path(settings.docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)

    saved_files: list[str] = []
    for upload in files:
        raw_name = upload.filename or ""
        safe_name = Path(raw_name).name.strip()
        if not safe_name or safe_name in {".", ".."}:
            raise HTTPException(status_code=400, detail="Invalid filename.")
        ext = Path(safe_name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type '{ext}'. Allowed: .pdf, .md, .txt",
            )

        data = await upload.read()
        if not data:
            raise HTTPException(status_code=400, detail=f"File '{safe_name}' is empty.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File '{safe_name}' exceeds 50 MB limit.",
            )

        target = (docs_dir / safe_name).resolve()
        if target.parent != docs_dir.resolve():
            raise HTTPException(status_code=400, detail="Invalid upload path.")
        target.write_bytes(data)
        saved_files.append(safe_name)
        log_broker.emit("upload", f"Saved '{safe_name}' ({round(len(data)/1024, 1)} KB) to docs/")

    try:
        async with _qdrant_lock:
            await asyncio.to_thread(_run_ingest_with_logs, force)
            total_chunks, docs = await asyncio.to_thread(_read_local_inventory)
    except Exception as exc:
        log_broker.emit("ingest", f"Ingestion failed: {exc}", level="ERROR")
        raise HTTPException(status_code=500, detail=f"Ingestion failed: {exc}") from exc

    return {
        "uploaded": saved_files,
        "total_chunks": total_chunks,
        "documents": docs,
    }


@app.post("/api/ingest")
async def api_ingest(req: IngestRequest):
    """Trigger document indexing on existing DOCS_DIR files."""
    try:
        async with _qdrant_lock:
            await asyncio.to_thread(_run_ingest_with_logs, req.force)
            total_chunks, docs = await asyncio.to_thread(_read_local_inventory)
    except Exception as exc:
        log_broker.emit("ingest", f"Ingestion failed: {exc}", level="ERROR")
        raise HTTPException(status_code=500, detail=f"Ingestion failed: {exc}") from exc

    return {"total_chunks": total_chunks, "documents": docs}


@app.get("/api/document-page")
async def api_document_page(
    source: str = Query(..., min_length=1),
    page: int = Query(1, ge=1),
):
    """Fetch indexed chunks for a specific source document and page."""
    log_broker.emit("mcp", f"Calling get_document_page(source='{source}', page={page})")
    t0 = time.perf_counter()
    async with _qdrant_lock:
        text, _ = await asyncio.to_thread(
            _execute_tool_sync, "get_document_page", {"source": source, "page": page}
        )
    ms = round((time.perf_counter() - t0) * 1000)
    log_broker.emit("mcp", f"get_document_page returned {len(text)} chars ({ms} ms)")
    return {"source": source, "page": page, "content": text}


@app.get("/api/document-chunks")
async def api_document_chunks(source: str = Query(..., min_length=1)):
    """Inspect exact chunk breakdown, character lengths, and sparse tokens for a document."""
    t0 = time.perf_counter()
    async with _qdrant_lock:
        data = await asyncio.to_thread(_read_document_chunks_sync, source)
    ms = round((time.perf_counter() - t0) * 1000)
    log_broker.emit("inspect", f"Loaded {data['total_chunks']} chunks for '{source}' ({ms} ms)")
    return data


@app.post("/api/chat/stream")
async def api_chat_stream(req: ChatRequest):
    """Stream agent reasoning, RAG tool calls, and grounded answer tokens over SSE."""
    user_message = req.message.strip()
    if not user_message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    settings = load_settings()
    modal_client = ModalClient(settings)
    log_broker.emit("chat", f"User query received ({len(user_message)} chars)")

    history: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for msg in req.history[-16:]:
        role = msg.get("role")
        content = msg.get("content", "")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            history.append({"role": role, "content": content})
    history.append({"role": "user", "content": user_message})

    async def event_generator():
        queue: asyncio.Queue[dict | None] = asyncio.Queue()

        async def run_pipeline() -> None:
            try:
                final_answer = ""
                for step in range(5):
                    t_llm = time.perf_counter()
                    log_broker.emit(
                        "llm",
                        f"Step {step + 1}: Calling {settings.llm_model} (/v1/chat/completions, stream=True)",
                    )
                    payload = {
                        "model": settings.llm_model,
                        "messages": history,
                        "tools": OPENAI_TOOLS,
                        "tool_choice": "auto",
                        "temperature": 0.1,
                    }
                    response = await modal_client.chat_completions_stream(
                        payload,
                        on_reasoning=lambda txt: queue.put_nowait(
                            {"type": "reasoning", "step": step + 1, "text": txt}
                        ),
                        on_content=lambda txt: queue.put_nowait(
                            {"type": "token", "step": step + 1, "text": txt}
                        ),
                    )
                    llm_ms = round((time.perf_counter() - t_llm) * 1000)
                    message = response["choices"][0]["message"]
                    history.append(message)

                    tool_calls = message.get("tool_calls") or []
                    if not tool_calls:
                        final_answer = message.get("content") or ""
                        log_broker.emit(
                            "llm",
                            f"Step {step + 1}: Final answer ready ({len(final_answer)} chars, {llm_ms} ms)",
                        )
                        break

                    log_broker.emit(
                        "llm",
                        f"Step {step + 1}: Model requested {len(tool_calls)} tool call(s) ({llm_ms} ms)",
                    )
                    for tc in tool_calls:
                        fn_name = tc["function"]["name"]
                        raw_args = tc["function"].get("arguments", "{}")
                        try:
                            args = (
                                json.loads(raw_args)
                                if isinstance(raw_args, str)
                                else raw_args
                            )
                        except json.JSONDecodeError:
                            args = {}

                        log_broker.emit("mcp", f"Executing {fn_name}({args})")
                        await queue.put(
                            {
                                "type": "tool_call",
                                "step": step + 1,
                                "name": fn_name,
                                "args": args,
                            }
                        )
                        t_tool = time.perf_counter()
                        trace = None
                        try:
                            async with _qdrant_lock:
                                tool_text, trace = await asyncio.to_thread(
                                    _execute_tool_sync, fn_name, args
                                )
                        except Exception as exc:
                            tool_text = f"Tool error: {exc}"
                            log_broker.emit("mcp", tool_text, level="ERROR")
                        tool_ms = round((time.perf_counter() - t_tool) * 1000)
                        log_broker.emit(
                            "mcp",
                            f"Completed {fn_name} -> {len(tool_text)} chars ({tool_ms} ms)",
                        )
                        if trace:
                            tm = trace["timings_ms"]
                            log_broker.emit(
                                "rag",
                                f"Dense top={len(trace['dense_top'])}, Sparse tokens={len(trace['sparse_tokens'])}, "
                                f"RRF={trace['rrf_count']} candidates (embed={tm['embed']}ms, qdrant={tm['qdrant_rrf']}ms)",
                            )
                            log_broker.emit(
                                "rerank",
                                f"Executed={trace['rerank_executed']} | {trace['rerank_reason']} ({tm['rerank']}ms)",
                            )
                            await queue.put(
                                {
                                    "type": "rag_trace",
                                    "step": step + 1,
                                    "trace": trace,
                                }
                            )

                        await queue.put(
                            {
                                "type": "tool_result",
                                "step": step + 1,
                                "name": fn_name,
                                "output": tool_text,
                            }
                        )
                        history.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.get("id", fn_name),
                                "name": fn_name,
                                "content": tool_text,
                            }
                        )
                else:
                    final_answer = "Reached maximum tool-calling steps without a final answer."
                    log_broker.emit("chat", final_answer, level="WARN")

                await queue.put({"type": "done", "answer": final_answer})
            except Exception as exc:
                log_broker.emit("chat", f"Pipeline error: {exc}", level="ERROR")
                await queue.put({"type": "error", "message": str(exc)})
            finally:
                await queue.put(None)

        task = asyncio.create_task(run_pipeline())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield _sse(item)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(event_generator(), media_type="text/event-stream")
