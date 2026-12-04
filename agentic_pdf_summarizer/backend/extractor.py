"""PyMuPDF text extraction, scanned-PDF detection, and BART input-length validation."""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

from backend.config import Settings, get_settings

MIN_USABLE_TEXT_CHARS = 40


@dataclass
class ExtractionOutcome:
    """Result of extracting and validating text from a downloaded PDF."""

    status: str  # "extracted", "empty_or_scanned", "exceeds_input_limit", "extraction_failed"
    extracted_text: str = ""
    title: str | None = None
    page_count: int = 0
    char_count: int = 0
    estimated_token_count: int = 0
    extraction_time_sec: float = 0.0
    error_message: str | None = None


def estimate_bart_tokens(text: str) -> int:
    """Estimate BPE token count conservatively for BART's 1024-token input window."""
    if not text:
        return 0
    lexical_units = re.findall(r"\w+|[^\w\s]", text)
    return math.ceil(len(lexical_units) * 1.25)


def clean_extracted_text(raw_text: str) -> str:
    """Normalize whitespace while preserving paragraph breaks."""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw_text.splitlines()]
    joined = "\n".join(lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


class PDFTextExtractor:
    """Extracts text from local PDFs via PyMuPDF and enforces BART input-length limits."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def extract(self, file_path: str | Path) -> ExtractionOutcome:
        """Extract text from file_path and validate usability and BART token limits."""
        start_ts = time.perf_counter()
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            return ExtractionOutcome(
                status="extraction_failed",
                extraction_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=f"Local PDF file not found: {path}",
            )

        try:
            doc = fitz.open(str(path))
        except Exception as exc:
            return ExtractionOutcome(
                status="extraction_failed",
                extraction_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=f"PyMuPDF failed to open PDF '{path.name}': {exc}",
            )

        try:
            page_count = len(doc)
            metadata_title = (doc.metadata or {}).get("title") or ""
            metadata_title = metadata_title.strip() or None

            pages_text: list[str] = []
            for page in doc:
                text = page.get_text("text") or ""
                if text.strip():
                    pages_text.append(text)

            cleaned = clean_extracted_text("\n\n".join(pages_text))
            char_count = len(cleaned)
            estimated_tokens = estimate_bart_tokens(cleaned)
            elapsed = round(time.perf_counter() - start_ts, 4)

            if char_count < MIN_USABLE_TEXT_CHARS:
                return ExtractionOutcome(
                    status="empty_or_scanned",
                    extracted_text=cleaned,
                    title=metadata_title,
                    page_count=page_count,
                    char_count=char_count,
                    estimated_token_count=estimated_tokens,
                    extraction_time_sec=elapsed,
                    error_message=(
                        "Document has no usable extractable text (likely scanned/image-only or empty PDF; "
                        "OCR is not enabled in this version)."
                    ),
                )

            max_tokens = self.settings.bart_max_input_tokens
            if not self.settings.summarize_long_pdfs and estimated_tokens > max_tokens:
                return ExtractionOutcome(
                    status="exceeds_input_limit",
                    extracted_text=cleaned,
                    title=metadata_title,
                    page_count=page_count,
                    char_count=char_count,
                    estimated_token_count=estimated_tokens,
                    extraction_time_sec=elapsed,
                    error_message=(
                        f"Extracted text (~{estimated_tokens} estimated tokens across {page_count} page(s), "
                        f"{char_count} characters) exceeds BART's {max_tokens}-token input limit. "
                        "Document was not truncated or summarized."
                    ),
                )

            return ExtractionOutcome(
                status="extracted",
                extracted_text=cleaned,
                title=metadata_title,
                page_count=page_count,
                char_count=char_count,
                estimated_token_count=estimated_tokens,
                extraction_time_sec=elapsed,
            )
        except Exception as exc:
            return ExtractionOutcome(
                status="extraction_failed",
                extraction_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=f"Text extraction failed for '{path.name}': {exc}",
            )
        finally:
            doc.close()
