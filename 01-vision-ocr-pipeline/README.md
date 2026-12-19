# 01 — Vision OCR & Structured Extraction Pipeline (Version 1: Non-Agentic)

> **Architecture Type:** Non-Agentic GenAI Pipeline (Single Vision-LLM Call → Pydantic Validation → Deterministic Python Audit).

---

## 1. How It Works

```mermaid
flowchart LR
    IMG["Local Image (.png / .jpg)"] --> B64["Base64 Encode (Python)"]
    B64 --> VLM["Colab Ollama: qwen2.5vl:7b<br/>(format = Pydantic JSON Schema)"]
    VLM --> PYD["Pydantic Validation<br/>(InvoiceExtraction / DocumentExtraction)"]
    PYD --> GUARD["Deterministic Math & Sanity Guardrail<br/>(Invoice subtotal + tax == total)"]
    GUARD --> OUT["Clean JSON Report + Audit Flags"]
```

### Two Built-In Modes (`--mode`)
1. **`invoice` (`InvoiceExtraction`):** Extracts `vendor_name`, `invoice_number`, `invoice_date`, `currency`, `line_items[]`, `subtotal`, `tax_amount`, `total_amount`, and runs a deterministic Python math check (`subtotal + tax == total`, plus line-item sum check).
2. **`document` (`DocumentExtraction`):** Extracts `document_type`, `title`, `detected_language`, `raw_text_lines[]`, `concise_summary`, `key_points[]`, and `action_items[]` from screenshots, notes, or error screens.

---

## 2. Why Non-Agentic for Version 1?
- **Predictable & Fast:** Only **1 LLM call** per image.
- **No Tool-Calling Dependency:** Works natively on `qwen2.5vl:7b` (which does not support Ollama `bind_tools()`, but *does* support Ollama structured `format` JSON Schema).
- **Safe by Design:** Arithmetic errors are caught deterministically in Python rather than trusting the VLM's math.

*(Version 2 later can wrap this exact pipeline inside a LangGraph/ADK loop for auto-retry on validation mismatch, DB storage, and human approval.)*

---

## 3. Running Locally Against Colab Ollama

### Option A: FastAPI Web UI (Recommended — Drag & Drop Upload)
1. Start Ollama (`qwen2.5vl:7b`) + `cloudflared` on Google Colab.
2. Start the FastAPI server on your PC:
   ```powershell
   cd 01-vision-ocr-pipeline
   python -m pip install -r requirements.txt

   $env:OLLAMA_BASE_URL = "https://<your-tunnel>.trycloudflare.com"
   $env:OLLAMA_MODEL = "qwen2.5vl:7b"

   python app.py
   ```
3. Open **`http://127.0.0.1:8000`** for the Upload Web UI (or **`http://127.0.0.1:8000/docs`** for FastAPI Swagger docs).

### Option B: CLI Mode
   ```powershell
   # Mode 1: Invoice / Receipt
   python vision_ocr_v1.py --mode invoice --image path\to\bill.jpg

   # Mode 2: General Document / Screenshot
   python vision_ocr_v1.py --mode document --image path\to\screenshot.png
   ```
4. Run offline deterministic tests (no GPU or internet needed):
   ```powershell
   python -m unittest discover -s tests -v
   ```
