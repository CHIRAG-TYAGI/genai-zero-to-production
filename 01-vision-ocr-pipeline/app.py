"""FastAPI Web UI & REST API for Vision OCR v1 (Non-Agentic Pipeline)."""

import os
import sys
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from schemas import ModeName
from vision_ocr_v1 import SUPPORTED_SUFFIXES, run_pipeline_from_bytes

STATIC_INDEX = BASE_DIR / "static" / "index.html"

app = FastAPI(
    title="Vision OCR v1 (Non-Agentic Pipeline)",
    description="Upload bills, invoices, or screenshots to extract Pydantic-validated JSON via Ollama.",
    version="1.0.0",
)


@app.get("/", include_in_schema=False)
def serve_ui() -> FileResponse:
    """Serve the single-page image upload web UI."""
    return FileResponse(STATIC_INDEX)


@app.get("/api/config")
def get_default_config() -> dict:
    """Expose default Ollama endpoint and model configured via environment variables."""
    return {
        "base_url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        "model": os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b"),
    }


@app.post("/extract")
async def extract_from_image(
    file: UploadFile = File(...),
    mode: ModeName = Form("document"),
    base_url: str = Form(""),
    model: str = Form(""),
) -> dict:
    """Extract structured JSON from an uploaded image and run deterministic audit checks."""
    filename = file.filename or "uploaded.png"
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file '{filename}'. Allowed extensions: {sorted(SUPPORTED_SUFFIXES)}",
        )

    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        return run_pipeline_from_bytes(
            mode=mode,
            image_bytes=image_bytes,
            filename=filename,
            base_url=base_url.strip() or None,
            model=model.strip() or None,
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to reach Ollama server: {exc}",
        ) from exc
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="127.0.0.1", port=port)
