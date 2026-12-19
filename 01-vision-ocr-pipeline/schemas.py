"""Pydantic schemas, mode registry, and deterministic guardrails for Vision OCR v1."""

from typing import Callable, Literal
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    """Single item extracted from a bill or invoice."""

    description: str = Field(..., description="Item or service description.")
    quantity: float = Field(1.0, ge=0.0, description="Quantity purchased.")
    unit_price: float = Field(0.0, ge=0.0, description="Price per unit.")
    line_total: float = Field(0.0, ge=0.0, description="Total for this line item.")


class InvoiceExtraction(BaseModel):
    """Structured extraction contract for bills, receipts, and invoices."""

    vendor_name: str = Field(..., description="Merchant or vendor name; 'UNKNOWN' if unreadable.")
    invoice_number: str = Field("UNKNOWN", description="Invoice or receipt identifier.")
    invoice_date: str = Field("UNKNOWN", description="Invoice date as printed (e.g., YYYY-MM-DD).")
    currency: str = Field("INR", description="Currency code or symbol (e.g., INR, USD).")
    line_items: list[LineItem] = Field(default_factory=list, description="Extracted line items.")
    subtotal: float = Field(0.0, ge=0.0, description="Subtotal before tax.")
    tax_amount: float = Field(0.0, ge=0.0, description="Total tax amount (GST/VAT/etc.).")
    total_amount: float = Field(0.0, ge=0.0, description="Final payable grand total.")


class DocumentExtraction(BaseModel):
    """Structured extraction contract for screenshots, notes, and general documents."""

    document_type: str = Field(..., description="Category such as error_screenshot, notes, form, or article.")
    title: str = Field(..., description="Short descriptive title for the image content.")
    detected_language: str = Field("English", description="Primary language visible in the image.")
    raw_text_lines: list[str] = Field(default_factory=list, description="Key verbatim text lines read from the image.")
    concise_summary: str = Field(..., description="2-3 sentence summary of what is shown.")
    key_points: list[str] = Field(default_factory=list, description="Important takeaways or facts extracted.")
    action_items: list[str] = Field(default_factory=list, description="Recommended next actions, if any.")


class AuditResult(BaseModel):
    """Deterministic Python validation outcome independent of LLM judgment."""

    passed: bool
    warnings: list[str] = Field(default_factory=list)
    computed_items_sum: float | None = None
    computed_grand_total: float | None = None


def audit_invoice(invoice: InvoiceExtraction, tolerance: float = 0.5) -> AuditResult:
    """Verify invoice arithmetic deterministically so LLM math mistakes never slip through."""
    warnings: list[str] = []
    items_sum = round(sum(item.line_total for item in invoice.line_items), 2)
    expected_total = round(invoice.subtotal + invoice.tax_amount, 2)

    if invoice.line_items and abs(items_sum - invoice.subtotal) > tolerance:
        warnings.append(
            f"Line items sum ({items_sum}) differs from subtotal ({invoice.subtotal})."
        )

    if abs(expected_total - invoice.total_amount) > tolerance:
        warnings.append(
            f"Subtotal + tax ({expected_total}) differs from total_amount ({invoice.total_amount})."
        )

    if invoice.vendor_name.strip().upper() in {"", "UNKNOWN"}:
        warnings.append("Vendor name could not be confidently read.")

    return AuditResult(
        passed=len(warnings) == 0,
        warnings=warnings,
        computed_items_sum=items_sum,
        computed_grand_total=expected_total,
    )


def audit_document(doc: DocumentExtraction) -> AuditResult:
    """Verify document extraction contains non-empty summary and readable text."""
    warnings: list[str] = []
    if not doc.concise_summary.strip():
        warnings.append("Extracted summary is empty.")
    if not doc.raw_text_lines:
        warnings.append("No text lines were extracted from the image.")

    return AuditResult(passed=len(warnings) == 0, warnings=warnings)


ModeName = Literal["invoice", "document"]

MODE_REGISTRY: dict[
    ModeName,
    tuple[type[BaseModel], Callable[[BaseModel], AuditResult], str],
] = {
    "invoice": (
        InvoiceExtraction,
        audit_invoice,
        (
            "You are a precise OCR & invoice extraction engine. Read the image carefully and extract "
            "all visible fields into the exact JSON schema. Do NOT guess missing values—use 'UNKNOWN' "
            "for unreadable strings and 0.0 for missing numbers."
        ),
    ),
    "document": (
        DocumentExtraction,
        audit_document,
        (
            "You are a precise OCR & visual document analyzer. Read all visible text in the image, "
            "capture key verbatim lines in raw_text_lines, and summarize accurately in the exact JSON "
            "schema. Do NOT invent text that is not visible in the image."
        ),
    ),
}
