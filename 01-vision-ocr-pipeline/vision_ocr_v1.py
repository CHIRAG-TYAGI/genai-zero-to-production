"""Version 1 (Non-Agentic) Vision OCR & Structured Extraction Pipeline.

Shared core used by both the CLI and FastAPI web app:
  1. Validates and optionally downscales large images (<= 1280px max side)
  2. Base64-encodes image bytes
  3. Streams Ollama `/api/chat` with `format=<Pydantic JSON Schema>` to avoid proxy timeouts
  4. Validates output via Pydantic (`InvoiceExtraction` or `DocumentExtraction`)
  5. Runs deterministic Python math/sanity guardrails
"""

import argparse
import base64
import io
import json
import os
from pathlib import Path

import requests
from PIL import Image

from schemas import MODE_REGISTRY, ModeName

SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def resize_image_bytes(image_bytes: bytes, max_dim: int = 1280) -> bytes:
    """Downscale oversized images cleanly to cut VLM token count and latency."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        if max(img.size) <= max_dim:
            return image_bytes
        resized = img.copy()
        resized.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        if resized.mode in {"RGBA", "P"}:
            resized = resized.convert("RGB")
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=90)
        return buf.getvalue()


def encode_image_base64(image_path: Path) -> tuple[bytes, str]:
    """Validate a local image path and return `(raw_bytes, suffix)`."""
    if not image_path.is_file():
        raise FileNotFoundError(f"Image file not found: {image_path}")
    suffix = image_path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(
            f"Unsupported image extension '{image_path.suffix}'. Supported: {sorted(SUPPORTED_SUFFIXES)}"
        )
    return image_path.read_bytes(), suffix


def call_ollama_vision(
    base_url: str,
    model: str,
    prompt: str,
    image_b64: str,
    json_schema: dict,
    num_ctx: int = 4096,
    timeout: int = 180,
) -> str:
    """Stream structured JSON from Ollama `/api/chat` to avoid Cloudflare 524 idle timeouts."""
    endpoint = f"{base_url.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "stream": True,
        "format": json_schema,
        "keep_alive": "30m",
        "options": {"temperature": 0.0, "num_ctx": num_ctx},
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [image_b64],
            }
        ],
    }
    chunks: list[str] = []
    with requests.post(endpoint, json=payload, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines(decode_unicode=True):
            if not line:
                continue
            item = json.loads(line)
            content = item.get("message", {}).get("content", "")
            if content:
                chunks.append(content)
            if item.get("done"):
                break
    return "".join(chunks)


def run_pipeline_from_bytes(
    mode: ModeName,
    image_bytes: bytes,
    filename: str = "uploaded.png",
    base_url: str | None = None,
    model: str | None = None,
    max_dim: int = 1280,
) -> dict:
    """Execute the deterministic Vision OCR -> Pydantic -> Audit pipeline from image bytes."""
    if mode not in MODE_REGISTRY:
        raise ValueError(f"Unsupported mode '{mode}'. Choose from: {list(MODE_REGISTRY)}")
    if not image_bytes:
        raise ValueError("Uploaded image is empty.")

    schema_cls, audit_fn, prompt = MODE_REGISTRY[mode]
    resolved_url = (base_url or os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434").strip()
    resolved_model = (model or os.getenv("OLLAMA_MODEL") or "qwen2.5vl:7b").strip()

    optimized_bytes = resize_image_bytes(image_bytes, max_dim=max_dim)
    image_b64 = base64.b64encode(optimized_bytes).decode("ascii")

    raw_json = call_ollama_vision(
        base_url=resolved_url,
        model=resolved_model,
        prompt=prompt,
        image_b64=image_b64,
        json_schema=schema_cls.model_json_schema(),
    )

    extracted = schema_cls.model_validate_json(raw_json)
    audit = audit_fn(extracted)

    return {
        "mode": mode,
        "model": resolved_model,
        "image": filename,
        "extracted": extracted.model_dump(),
        "audit": audit.model_dump(),
    }


def run_pipeline(
    mode: ModeName,
    image_path: Path,
    base_url: str | None = None,
    model: str | None = None,
) -> dict:
    """Execute the Vision OCR pipeline from a local image file path."""
    raw_bytes, _ = encode_image_base64(image_path)
    return run_pipeline_from_bytes(
        mode=mode,
        image_bytes=raw_bytes,
        filename=image_path.name,
        base_url=base_url,
        model=model,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Vision OCR v1 (Non-Agentic) Pipeline")
    parser.add_argument("--mode", choices=["invoice", "document"], required=True, help="Extraction mode.")
    parser.add_argument("--image", type=Path, required=True, help="Path to local image file.")
    parser.add_argument("--base-url", default=None, help="Ollama server URL (overrides OLLAMA_BASE_URL).")
    parser.add_argument("--model", default=None, help="Ollama vision model tag (overrides OLLAMA_MODEL).")
    parser.add_argument("--out", type=Path, default=None, help="Optional path to save output JSON.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_pipeline(
        mode=args.mode,
        image_path=args.image,
        base_url=args.base_url,
        model=args.model,
    )
    formatted = json.dumps(result, indent=2, ensure_ascii=False)
    print(formatted)
    if args.out:
        args.out.write_text(formatted, encoding="utf-8")


if __name__ == "__main__":
    main()
