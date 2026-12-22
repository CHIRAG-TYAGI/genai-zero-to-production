# GenAI: Zero to Production

A hands-on learning workspace for building **practical, self-hosted & API-backed Generative AI pipelines**—covering Vision OCR, Text-to-Speech, RAG, Fine-Tuning, and Creative Media—before graduating to autonomous agentic systems.

> **Companion Track:** Pairs with `ai-agents-zero-to-architect` (Agentic Workflows & Multi-Agent Orchestration). Here we master the **GenAI building blocks** cleanly—starting with reliable **non-agentic pipelines** and deterministic guardrails.

---

## Modules

| # | Module | Pattern | Status |
| :--- | :--- | :--- | :--- |
| **01** | [`01-vision-ocr-pipeline/`](./01-vision-ocr-pipeline/) | **Version 1 (Non-Agentic):** Image → `qwen2.5vl:7b` JSON → Pydantic + Deterministic Math Guardrail *(Invoice & General Document modes)* | **Ready** |
| **02** | `02-tts-voice-pipeline/` | Open-source Hindi/English TTS (`Kokoro-82M`, `Indic Parler-TTS`, `Qwen3-TTS`) | Planned |
| **03** | [`03-rag-and-embeddings/`](./03-rag-and-embeddings/) | **Production Agentic RAG:** Hybrid Qdrant (Dense + Sparse BM25 + RRF) → Neural Reranker → Official `mcp` 2.x Tools → FastAPI Web UI, Live Logs & Flow Visualizer (`/flow`), backed by Free Kaggle `T4 x2` / Colab / Modal GPU | **Ready** |
| **04** | `04-voice-to-voice-assistant/` | `faster-whisper` STT → LLM → TTS | Planned |
| **05** | `05-lora-finetuning-unsloth/` | Custom 4-bit QLoRA fine-tuning on Colab T4 → GGUF/Ollama | Planned |

---

## Study Notes & Workspace Skill

- **Master Notes:** [`genai-mastery-notes.md`](./genai-mastery-notes.md)
- **Workspace Skill:** [`.agents/skills/genai-learning-architect/SKILL.md`](./.agents/skills/genai-learning-architect/SKILL.md)

---

## Quick Start (Module 01 — Vision OCR v1)

```powershell
cd 01-vision-ocr-pipeline
python -m pip install -r requirements.txt

# Point to your Ollama server (local or Colab Cloudflare tunnel)
$env:OLLAMA_BASE_URL = "https://<your-tunnel>.trycloudflare.com"
$env:OLLAMA_MODEL = "qwen2.5vl:7b"

# Invoice mode (extracts items, tax, total + verifies math in Python)
python vision_ocr_v1.py --mode invoice --image path\to\receipt.png

# General document / screenshot mode (extracts title, raw text, summary, action items)
python vision_ocr_v1.py --mode document --image path\to\screenshot.png
```
