"""Shared fixtures and real PDF generators for pytest."""

from __future__ import annotations

import pymupdf as fitz
import pytest

from backend.config import Settings


def make_pdf_bytes(pages_text: list[str], title: str | None = None) -> bytes:
    """Create a real valid PDF byte payload using PyMuPDF with proper text wrapping."""
    doc = fitz.open()
    if title:
        doc.set_metadata({"title": title})
    if not pages_text:
        doc.new_page()
    else:
        for text in pages_text:
            if not text:
                doc.new_page()
                continue
            words = text.split()
            # Chunk into ~250 words per page so long payloads stay cleanly inside page bounds
            chunk_size = 250
            chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [""]
            for chunk in chunks:
                page = doc.new_page()
                if chunk:
                    rect = fitz.Rect(50, 50, 545, 790)
                    page.insert_textbox(rect, chunk, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture(autouse=True)
def _isolate_private_url_setting(monkeypatch) -> None:
    """Keep SSRF private-URL blocking strict in tests regardless of local .env."""
    monkeypatch.setenv("ALLOW_PRIVATE_URLS", "false")


@pytest.fixture()
def temp_settings(tmp_path) -> Settings:
    return Settings(
        project_root=tmp_path,
        database_path=tmp_path / "data" / "test_registry.db",
        downloads_dir=tmp_path / "downloads",
        evaluation_dir=tmp_path / "evaluation_data",
        hf_token="hf_test_token",
        hf_bart_model="facebook/bart-large-cnn",
        default_max_depth=2,
        default_max_pages=20,
        request_timeout_seconds=5.0,
        crawl_delay_seconds=0.0,
        max_retries=1,
        bart_max_input_tokens=1024,
    )
