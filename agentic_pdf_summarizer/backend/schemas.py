"""Pydantic request and response schemas for the FastAPI backend."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from backend.config import get_settings
from backend.url_utils import validate_public_http_url


class CrawlRequest(BaseModel):
    website_url: str = Field(..., description="Target website URL to crawl via BFS.")
    max_depth: int = Field(default=1, ge=0, le=4, description="Maximum BFS link depth.")
    max_pages: int = Field(default=15, ge=1, le=100, description="Maximum HTML pages to visit.")
    dynamic_bfs: bool = Field(
        default=True,
        description="Enable dynamic priority-guided BFS depth and page budget adaptation.",
    )

    @field_validator("website_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        ok, _, err = validate_public_http_url(
            value,
            allow_private=get_settings().allow_private_urls,
        )
        if not ok:
            raise ValueError(err or "Please provide a valid http:// or https:// website URL.")
        return value.strip()


class DiscoveredPDFItem(BaseModel):
    pdf_url: str
    document_name: str
    source_page_url: str
    discovery_method: str
    content_type: str | None = None
    http_status: int | None = None


class CrawlErrorItem(BaseModel):
    url: str
    error_type: str
    message: str
    status_code: int | None = None


class CrawlResponse(BaseModel):
    website_url: str
    normalized_start_url: str
    pages_crawled: int
    crawled_pages: list[str]
    blocked_pages: list[str] = Field(default_factory=list)
    total_pdfs_found: int
    discovered_pdfs: list[DiscoveredPDFItem]
    candidate_links_checked: int
    blocked_by_protection: bool
    crawl_time_sec: float
    errors: list[CrawlErrorItem]


class ProcessRequest(BaseModel):
    website_url: str = Field(..., description="Target website URL to crawl, download, and summarize.")
    max_depth: int = Field(default=1, ge=0, le=4)
    max_pages: int = Field(default=15, ge=1, le=100)
    dynamic_bfs: bool = Field(
        default=True,
        description="Enable dynamic priority-guided BFS depth and page budget adaptation.",
    )
    hf_token: str | None = Field(
        default=None,
        description="Optional Hugging Face API token override for this request (not persisted to disk).",
    )

    @field_validator("website_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        ok, _, err = validate_public_http_url(
            value,
            allow_private=get_settings().allow_private_urls,
        )
        if not ok:
            raise ValueError(err or "Please provide a valid http:// or https:// website URL.")
        return value.strip()


class ManualPDFUrlRequest(BaseModel):
    pdf_url: str = Field(..., description="Direct public HTTP/HTTPS URL of a PDF document to process.")
    hf_token: str | None = Field(
        default=None,
        description="Optional Hugging Face API token override for this request (not persisted to disk).",
    )

    @field_validator("pdf_url")
    @classmethod
    def validate_pdf_url(cls, value: str) -> str:
        ok, _, err = validate_public_http_url(
            value,
            allow_private=get_settings().allow_private_urls,
        )
        if not ok:
            raise ValueError(err or "Please provide a valid public http:// or https:// PDF URL.")
        return value.strip()


class DocumentResultItem(BaseModel):
    id: int | None = None
    document_name: str
    source_url: str
    source_page_url: str | None = None
    download_status: str
    processing_status: str
    summary: str | None = None
    error_message: str | None = None
    first_seen_at: str | None = None
    last_seen_at: str | None = None
    downloaded_at: str | None = None
    processed_at: str | None = None
    page_count: int | None = None
    sha256_checksum: str | None = None
    is_reused: bool = False
    processing_time_sec: float | None = None


class ProcessingOverview(BaseModel):
    website_url: str
    pages_crawled: int = 0
    blocked_pages: int = 0
    total_pdfs_found: int = 0
    valid_pdfs: int = 0
    new_pdfs_downloaded: int = 0
    new_pdfs_processed: int = 0
    previous_pdfs_reused: int = 0
    successfully_processed_pdfs: int = 0
    failed_pdfs: int = 0
    blocked_by_protection: bool = False
    crawl_time_sec: float = 0.0
    total_workflow_time_sec: float = 0.0


class ProcessResponse(BaseModel):
    run_id: str
    status: str
    website_url: str
    total_pdfs_found: int
    valid_pdfs: int
    new_pdfs_processed: int
    previous_pdfs_reused: int
    failed_pdfs: int
    overview: ProcessingOverview
    documents: list[DocumentResultItem]
    crawled_pages: list[str]
    errors: list[dict[str, Any]]


class AsyncProcessStartResponse(BaseModel):
    run_id: str
    status: str
    website_url: str
    message: str


class DocumentsListResponse(BaseModel):
    total: int
    stats: dict[str, int]
    documents: list[dict[str, Any]]


class SummaryPairInput(BaseModel):
    document_name: str
    generated_summary: str
    reference_summary: str


class EvaluationRunRequest(BaseModel):
    report_name: str = Field(default="Evaluation Report")
    target_url: str | None = None
    ground_truth_urls: list[str] = Field(default_factory=list)
    summary_pairs: list[SummaryPairInput] = Field(default_factory=list)


class AutoEvaluationRequest(BaseModel):
    run_id: str | None = None
    selected_document_names: list[str] | None = None
    reference_overrides: dict[str, str] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str
    database_connected: bool
    hf_token_configured: bool
    bart_model: str
    total_documents_in_registry: int
