"""Offline unit tests for Vision OCR v1 schemas, guardrails, CLI, and FastAPI UI."""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import app
from schemas import (
    DocumentExtraction,
    InvoiceExtraction,
    LineItem,
    audit_document,
    audit_invoice,
)
from vision_ocr_v1 import encode_image_base64, resize_image_bytes, run_pipeline


def make_png_bytes(width: int = 64, height: int = 64) -> bytes:
    """Create a valid in-memory PNG image for tests."""
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(30, 60, 120)).save(buf, format="PNG")
    return buf.getvalue()


class TestVisionOcrPipeline(unittest.TestCase):
    def test_invoice_audit_passes_when_math_matches(self):
        inv = InvoiceExtraction(
            vendor_name="Chai Point",
            invoice_number="INV-101",
            invoice_date="2026-12-19",
            currency="INR",
            line_items=[
                LineItem(description="Masala Chai", quantity=2, unit_price=50.0, line_total=100.0),
                LineItem(description="Bun Maska", quantity=1, unit_price=80.0, line_total=80.0),
            ],
            subtotal=180.0,
            tax_amount=9.0,
            total_amount=189.0,
        )
        audit = audit_invoice(inv)
        self.assertTrue(audit.passed)
        self.assertEqual(audit.warnings, [])
        self.assertEqual(audit.computed_items_sum, 180.0)
        self.assertEqual(audit.computed_grand_total, 189.0)

    def test_invoice_audit_catches_llm_math_mismatch(self):
        inv = InvoiceExtraction(
            vendor_name="Sample Store",
            line_items=[LineItem(description="Notebook", quantity=1, unit_price=100.0, line_total=100.0)],
            subtotal=100.0,
            tax_amount=18.0,
            total_amount=150.0,
        )
        audit = audit_invoice(inv)
        self.assertFalse(audit.passed)
        self.assertEqual(len(audit.warnings), 1)
        self.assertIn("118.0", audit.warnings[0])

    def test_document_audit_flags_missing_text_lines(self):
        doc = DocumentExtraction(
            document_type="screenshot",
            title="Empty Read",
            raw_text_lines=[],
            concise_summary="Summary text present.",
        )
        audit = audit_document(doc)
        self.assertFalse(audit.passed)
        self.assertIn("No text lines", audit.warnings[0])

    def test_resize_and_encode_validation(self):
        large_png = make_png_bytes(2000, 1000)
        resized = resize_image_bytes(large_png, max_dim=1000)
        with Image.open(io.BytesIO(resized)) as img:
            self.assertLessEqual(max(img.size), 1000)

        with self.assertRaises(FileNotFoundError):
            encode_image_base64(Path("non_existent_image.png"))

        with tempfile.TemporaryDirectory() as tmp:
            txt_file = Path(tmp) / "note.txt"
            txt_file.write_text("hello", encoding="utf-8")
            with self.assertRaises(ValueError):
                encode_image_base64(txt_file)

    @patch("vision_ocr_v1.call_ollama_vision")
    def test_run_pipeline_invoice_and_document_modes(self, mock_vision):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "bill.png"
            img.write_bytes(make_png_bytes())

            mock_vision.return_value = json.dumps(
                {
                    "vendor_name": "Metro Mart",
                    "invoice_number": "MM-42",
                    "invoice_date": "2026-12-19",
                    "currency": "INR",
                    "line_items": [
                        {"description": "Coffee", "quantity": 1, "unit_price": 200.0, "line_total": 200.0}
                    ],
                    "subtotal": 200.0,
                    "tax_amount": 10.0,
                    "total_amount": 210.0,
                }
            )
            inv_res = run_pipeline("invoice", img, base_url="http://mock", model="qwen2.5vl:7b")
            self.assertTrue(inv_res["audit"]["passed"])
            self.assertEqual(inv_res["extracted"]["vendor_name"], "Metro Mart")

    @patch("vision_ocr_v1.call_ollama_vision")
    def test_fastapi_ui_and_extract_endpoint(self, mock_vision):
        client = TestClient(app)

        home = client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("Vision OCR v1", home.text)

        cfg = client.get("/api/config")
        self.assertEqual(cfg.status_code, 200)
        self.assertIn("model", cfg.json())

        bad = client.post(
            "/extract",
            files={"file": ("notes.txt", b"not an image", "text/plain")},
            data={"mode": "document"},
        )
        self.assertEqual(bad.status_code, 400)

        mock_vision.return_value = json.dumps(
            {
                "document_type": "system_info",
                "title": "System Summary",
                "detected_language": "English",
                "raw_text_lines": ["Total Physical Memory: 15.9 GB"],
                "concise_summary": "Shows Windows system info with 16 GB RAM.",
                "key_points": ["16 GB RAM"],
                "action_items": [],
            }
        )
        ok = client.post(
            "/extract",
            files={"file": ("msinfo.png", make_png_bytes(), "image/png")},
            data={"mode": "document", "base_url": "http://mock", "model": "qwen2.5vl:7b"},
        )
        self.assertEqual(ok.status_code, 200)
        body = ok.json()
        self.assertTrue(body["audit"]["passed"])
        self.assertEqual(body["extracted"]["title"], "System Summary")


if __name__ == "__main__":
    unittest.main()
