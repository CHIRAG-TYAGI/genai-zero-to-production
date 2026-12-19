# GenAI Mastery — Architecture & Learning Notes

> Living study notes for **GenAI: Zero to Production**—covering self-hosted models, multimodal pipelines, audio/TTS, RAG, fine-tuning, and deterministic guardrails.

---

## 1. Non-Agentic GenAI Pipelines vs. Agentic AI

Not every AI application needs autonomous loops or multi-agent routing:

| Pattern | Control Flow | Best Used For | Example in This Repo |
| :--- | :--- | :--- | :--- |
| **Non-Agentic Pipeline (v1)** | Fixed steps controlled by Python (`Input → Model JSON → Pydantic → Guardrail`) | Fast, predictable extraction, classification, OCR, TTS, translation | [`01-vision-ocr-pipeline/`](./01-vision-ocr-pipeline/) |
| **Agentic Workflow (v2)** | LLM decides retries, tool calls, or human escalation in a loop | Multi-step research, self-correcting extraction, DB/API actions | Future v2 upgrade (retry + tools + HITL) |

**Rule of Thumb:** Build **Version 1 non-agentic** first. Add agentic retry loops or tool calling only when deterministic pipelines cannot handle the ambiguity.

---

## 2. Self-Hosted Open-Source Stack (₹0 Learning → Low-Cost Cloud)

| Capability | Recommended Models | VRAM (Quantized) | Host Notes |
| :--- | :--- | :--- | :--- |
| **Vision + Text OCR** | `qwen2.5vl:7b` *(or `qwen3-vl:8b`)* | ~6–10 GB | Supports Ollama structured `format` (JSON Schema); `qwen2.5vl:7b` does **not** support `bind_tools()`. |
| **Tool-Calling LLM** | `qwen2.5:7b`, `llama3.2`, `qwen3:8b` | ~5–10 GB | Required for ReAct / MCP tool loops. |
| **Text-to-Speech (TTS)** | `Kokoro-82M` / `Indic Parler-TTS` / `Qwen3-TTS` | < 1 GB to 5 GB | `Kokoro` uses Devanagari (`lang_code="h"`) for Hindi; `Indic Parler-TTS` / `Qwen3-TTS` give richer Hindi & voice cloning. |
| **Image Generation** | `SDXL` (`Fooocus` / `Juggernaut XL`) / `FLUX` | ~6–12 GB | `SDXL` runs smoothly in 6–12s on Colab T4; `FLUX` shines on 24 GB GPUs (RTX 3090). |
| **Song Generation** | `ACE-Step 1.5` / `DiffRhythm` | < 4–8 GB | Full songs with vocals & lyrics in ~2–10s (Apache 2.0 / MIT). |

### Cost Reality (Strictly in INR)
- **Learning Mode (₹0):** Google Colab Free T4 (`15 GB VRAM`, `~90 min` idle timeout, max `12 hr` session) + `cloudflared` (`--protocol http2`).
- **Cheap Persistent Servers:** Vast.ai `RTX 3060 12GB` (**₹5–₹14/hr**), `RTX 3090 24GB` (**₹17–₹32/hr**); Indian INR clouds like Jarvislabs (`L4` **~₹41/hr**) / E2E Networks (`T4` **~₹30/hr**, `L4` **~₹49/hr**).

---

## 3. Production Reliability Rules (Lessons Learned)

1. **Structured Outputs Over Free-Form Text:** Pass Pydantic's `.model_json_schema()` into Ollama's `format` parameter so the model emits valid JSON matching your contract.
2. **Never Trust LLM Math or Policy Checks:** Always verify arithmetic (`sum(items) + tax == total`) and compliance rules in deterministic Python code.
3. **Model Cutoff & Anti-Hallucination:** Every LLM has a training cutoff; ground external facts with RAG/Search tools and instruct models to say `"I don't know"` rather than guessing.
4. **Windows PowerShell UTF-8:** In Windows PowerShell 5.1, send UTF-8 byte payloads (`[System.Text.Encoding]::UTF8.GetBytes(...)`) so Hindi/Devanagari characters are not corrupted.

---

## 4. Module Roadmap

- [x] **01 — Vision OCR & Structured Extraction (v1 Non-Agentic):** [`01-vision-ocr-pipeline/`](./01-vision-ocr-pipeline/)
- [ ] **02 — Multi-Language TTS Pipeline (`Kokoro-82M` + `Indic Parler-TTS` / `Qwen3-TTS`)**
- [ ] **03 — Local/Colab RAG over Markdown & PDFs (`nomic-embed-text` + FAISS)**
- [ ] **04 — Full Voice-to-Voice Assistant (`faster-whisper` + LLM + TTS)**
- [ ] **05 — QLoRA Fine-Tuning with Unsloth on Colab T4**
