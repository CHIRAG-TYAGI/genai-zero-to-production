"""Modal serverless GPU inference server for Production Agentic RAG.

Serves on a single FastAPI ASGI endpoint:
  - /v1/chat/completions : OpenAI-compatible LLM + tool calling + streaming (qwen3:8b via Ollama)
  - /embed & /v1/embeddings : Qwen/Qwen3-Embedding-0.6B (FP16, Matryoshka-ready)
  - /rerank : Qwen/Qwen3-Reranker-0.6B (batched FP16 log-softmax scoring)
  - /health : GPU VRAM and loaded-model diagnostics

Cost optimization:
  - Run `modal run modal_server.py::download_models` once on CPU (< $0.01) to cache
    all ~7.5 GB of model weights into persistent Modal Volumes before starting GPU.
  - GPU container scales down to 0 after 30s of inactivity (`scaledown_window=30`).
"""

import os
import subprocess
import time
import urllib.request
import modal

# Using L4 (24GB VRAM, Ada Lovelace) for fast inference within the $30/mo free credits.
GPU_TYPE = "L4"

HF_VOL_DIR = "/vol/hf"
OLLAMA_VOL_DIR = "/vol/ollama"
EMBED_MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"
RERANK_MODEL_ID = "Qwen/Qwen3-Reranker-0.6B"
LLM_MODEL_ID = "qwen3:8b"

hf_vol = modal.Volume.from_name("rag-hf-models", create_if_missing=True)
ollama_vol = modal.Volume.from_name("rag-ollama-models", create_if_missing=True)
api_secret = modal.Secret.from_name("rag-api-secret")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "pciutils", "zstd")
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    .pip_install(
        "fastapi[standard]>=0.115.0",
        "httpx>=0.28.0",
        "pydantic>=2.10.0",
        "torch>=2.5.0",
        "transformers>=4.51.0",
        "sentence-transformers>=2.7.0",
        "accelerate>=1.0.0",
        "huggingface_hub>=0.27.0",
    )
    .env(
        {
            "HF_HOME": HF_VOL_DIR,
            "OLLAMA_MODELS": OLLAMA_VOL_DIR,
            "OLLAMA_FLASH_ATTENTION": "1",
            "OLLAMA_KV_CACHE_TYPE": "q8_0",
            "OLLAMA_KEEP_ALIVE": "-1",
            "OLLAMA_NUM_PARALLEL": "2",
        }
    )
)

app = modal.App("prod-rag-server")


def _start_ollama_and_wait() -> subprocess.Popen:
    """Start local Ollama daemon inside container and wait for readiness."""
    proc = subprocess.Popen(
        ["ollama", "serve"],
        stdout=open("/tmp/ollama.log", "w"),
        stderr=subprocess.STDOUT,
        env=os.environ.copy(),
    )
    for _ in range(45):
        try:
            urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2)
            return proc
        except Exception:
            time.sleep(1)
    raise RuntimeError("Ollama failed to start inside container.")


@app.function(
    image=image,
    cpu=2,
    memory=4096,
    timeout=1800,
    volumes={HF_VOL_DIR: hf_vol, OLLAMA_VOL_DIR: ollama_vol},
)
def download_models():
    """One-time CPU job to pre-cache LLM, embedding, and reranker into Volumes."""
    from huggingface_hub import snapshot_download

    print(f"Downloading {EMBED_MODEL_ID} to {HF_VOL_DIR}...")
    snapshot_download(repo_id=EMBED_MODEL_ID)

    print(f"Downloading {RERANK_MODEL_ID} to {HF_VOL_DIR}...")
    snapshot_download(repo_id=RERANK_MODEL_ID)
    hf_vol.commit()

    print(f"Starting Ollama on CPU to pull {LLM_MODEL_ID}...")
    proc = _start_ollama_and_wait()
    try:
        subprocess.run(["ollama", "pull", LLM_MODEL_ID], check=True)
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    ollama_vol.commit()
    print("All models cached cleanly to Modal Volumes!")


@app.function(
    image=image,
    gpu=GPU_TYPE,
    volumes={HF_VOL_DIR: hf_vol, OLLAMA_VOL_DIR: ollama_vol},
    secrets=[api_secret],
    min_containers=0,
    scaledown_window=30,
    max_containers=1,
    timeout=600,
)
@modal.asgi_app()
def fastapi_entrypoint():
    """Boot Ollama + Qwen3 Embedding/Reranker on GPU and return FastAPI app."""
    import httpx
    import torch
    import torch.nn.functional as F
    from fastapi import FastAPI, Header, HTTPException, Request
    from fastapi.responses import JSONResponse, StreamingResponse
    from pydantic import BaseModel
    from sentence_transformers import SentenceTransformer
    from transformers import AutoModelForCausalLM, AutoTokenizer

    api_key = os.environ.get("MODAL_API_KEY", "")
    ollama_url = "http://localhost:11434"

    _start_ollama_and_wait()
    # Ensure LLM exists even if download_models was skipped
    tags_resp = urllib.request.urlopen(f"{ollama_url}/api/tags", timeout=5).read().decode()
    if LLM_MODEL_ID not in tags_resp:
        subprocess.run(["ollama", "pull", LLM_MODEL_ID], check=True)
        ollama_vol.commit()

    embed_model = SentenceTransformer(
        EMBED_MODEL_ID,
        device="cuda",
        model_kwargs={"torch_dtype": torch.float16},
    )

    rerank_tokenizer = AutoTokenizer.from_pretrained(RERANK_MODEL_ID, padding_side="left")
    if rerank_tokenizer.pad_token is None:
        rerank_tokenizer.pad_token = rerank_tokenizer.eos_token

    rerank_model = AutoModelForCausalLM.from_pretrained(
        RERANK_MODEL_ID,
        torch_dtype=torch.float16,
        device_map="cuda",
    ).eval()

    token_false_id = rerank_tokenizer.convert_tokens_to_ids("no")
    token_true_id = rerank_tokenizer.convert_tokens_to_ids("yes")

    rerank_prefix = (
        "<|im_start|>system\n"
        "Judge whether the Document meets the requirements based on the Query and the Instruct provided. "
        'Note that the answer can only be "yes" or "no".<|im_end|>\n'
        "<|im_start|>user\n"
    )
    rerank_suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    default_instruct = "Given a web search query, retrieve relevant passages that answer the query"

    web_app = FastAPI(title="Modal Production RAG Gateway")

    def verify_auth(x_api_key: str | None, authorization: str | None) -> None:
        token = x_api_key
        if not token and authorization and authorization.lower().startswith("bearer "):
            token = authorization.split(" ", 1)[1].strip()
        if not api_key or token != api_key:
            raise HTTPException(status_code=401, detail="Invalid or missing API key")

    class EmbedRequest(BaseModel):
        texts: list[str]
        is_query: bool = False
        dimensions: int | None = None

    class OpenAIEmbedRequest(BaseModel):
        input: str | list[str]
        model: str = EMBED_MODEL_ID
        dimensions: int | None = None
        is_query: bool = False

    class RerankRequest(BaseModel):
        query: str
        documents: list[str]
        top_k: int = 5
        instruction: str | None = None
        batch_size: int = 8
        max_length: int = 2048

    def _encode_texts(texts: list[str], is_query: bool, dimensions: int | None) -> list[list[float]]:
        kwargs = {"normalize_embeddings": True, "batch_size": 16}
        if is_query:
            kwargs["prompt_name"] = "query"
        vecs = embed_model.encode(texts, convert_to_tensor=True, **kwargs)
        if dimensions is not None and dimensions < vecs.shape[1]:
            vecs = F.normalize(vecs[:, :dimensions], p=2, dim=1)
        return vecs.cpu().tolist()

    @web_app.get("/health")
    def health():
        vram_alloc = round(torch.cuda.memory_allocated() / 1e9, 2)
        vram_total = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 2)
        return {
            "status": "ok",
            "gpu": GPU_TYPE,
            "llm": LLM_MODEL_ID,
            "embedding": EMBED_MODEL_ID,
            "reranker": RERANK_MODEL_ID,
            "pytorch_vram_gb": f"{vram_alloc} / {vram_total}",
        }

    @web_app.post("/embed")
    def embed(
        req: EmbedRequest,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ):
        verify_auth(x_api_key, authorization)
        if not req.texts:
            return {"embeddings": []}
        return {"embeddings": _encode_texts(req.texts, req.is_query, req.dimensions)}

    @web_app.post("/v1/embeddings")
    def openai_embeddings(
        req: OpenAIEmbedRequest,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ):
        verify_auth(x_api_key, authorization)
        texts = [req.input] if isinstance(req.input, str) else req.input
        if not texts:
            return {"object": "list", "data": [], "model": EMBED_MODEL_ID}
        vecs = _encode_texts(texts, req.is_query, req.dimensions)
        return {
            "object": "list",
            "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)],
            "model": EMBED_MODEL_ID,
        }

    @web_app.post("/rerank")
    def rerank(
        req: RerankRequest,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ):
        verify_auth(x_api_key, authorization)
        if not req.documents:
            return {"results": []}

        instruct = req.instruction or default_instruct
        prompts = [
            f"{rerank_prefix}<Instruct>: {instruct}\n<Query>: {req.query}\n<Document>: {doc}{rerank_suffix}"
            for doc in req.documents
        ]

        all_scores: list[float] = []
        with torch.no_grad():
            for start in range(0, len(prompts), req.batch_size):
                batch = prompts[start : start + req.batch_size]
                inputs = rerank_tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=req.max_length,
                    return_tensors="pt",
                ).to(rerank_model.device)
                logits = rerank_model(**inputs).logits[:, -1, :]
                pair_logits = torch.stack(
                    [logits[:, token_false_id], logits[:, token_true_id]], dim=1
                )
                probs = F.log_softmax(pair_logits, dim=1)[:, 1].exp()
                all_scores.extend(probs.cpu().tolist())

        ranked = sorted(
            [
                {"index": idx, "score": float(score), "text": doc}
                for idx, (score, doc) in enumerate(zip(all_scores, req.documents))
            ],
            key=lambda item: item["score"],
            reverse=True,
        )
        return {"results": ranked[: req.top_k]}

    @web_app.post("/v1/chat/completions")
    async def chat_completions(
        request: Request,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ):
        verify_auth(x_api_key, authorization)
        payload = await request.json()
        if payload.get("stream", False):
            async def event_stream():
                async with httpx.AsyncClient(timeout=180.0) as client:
                    async with client.stream(
                        "POST", f"{ollama_url}/v1/chat/completions", json=payload
                    ) as resp:
                        async for chunk in resp.aiter_bytes():
                            yield chunk

            return StreamingResponse(event_stream(), media_type="text/event-stream")

        async with httpx.AsyncClient(timeout=180.0) as client:
            resp = await client.post(f"{ollama_url}/v1/chat/completions", json=payload)
            return JSONResponse(status_code=resp.status_code, content=resp.json())

    return web_app
