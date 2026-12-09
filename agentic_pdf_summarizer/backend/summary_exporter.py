"""Summary export module for downloading structured PDF summaries."""

from __future__ import annotations

import re
from typing import Any


def build_downloadable_summary_text(doc: dict[str, Any]) -> tuple[str, str]:
    """Format a stored PDF document summary into a downloadable .txt payload.

    Returns (filename, content).
    """
    doc_name = str(doc.get("document_name") or "document.pdf")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", doc_name.rsplit(".", 1)[0]).strip("._-") or "document"
    filename = f"{stem}_summary.txt"

    source_url = str(doc.get("pdf_url") or doc.get("source_page_url") or "N/A")
    processed_at = str(doc.get("processed_at") or doc.get("last_seen_at") or "N/A")
    page_count = doc.get("page_count")
    pages_line = f"{page_count} page(s)" if page_count is not None else "N/A"
    summary_body = str(doc.get("summary") or "").strip()

    content = (
        f"Source Document: {doc_name}\n"
        f"Source URL: {source_url}\n"
        f"Pages: {pages_line}\n"
        f"Processed At: {processed_at}\n"
        f"{'-' * 60}\n\n"
        f"{summary_body}\n"
    )
    return filename, content
