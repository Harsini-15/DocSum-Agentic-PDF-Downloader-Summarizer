"""Centralized configuration for the Agentic PDF Crawling & Summarization backend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _resolve_path(env_key: str, default_rel: str) -> Path:
    raw = os.getenv(env_key, "").strip()
    if not raw:
        return PROJECT_ROOT / default_rel
    p = Path(raw)
    return p if p.is_absolute() else PROJECT_ROOT / p


DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
)


def _parse_cors_origins(raw: str) -> tuple[str, ...]:
    items = [part.strip() for part in raw.split(",") if part.strip()]
    return tuple(items) if items else DEFAULT_CORS_ORIGINS


def _parse_bool(raw: str, default: bool) -> bool:
    val = raw.strip().lower()
    if not val:
        return default
    return val in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    database_path: Path = _resolve_path("DATABASE_PATH", "data/pdf_registry.db")
    downloads_dir: Path = _resolve_path("DOWNLOADS_DIR", "downloads")
    evaluation_dir: Path = _resolve_path("EVALUATION_DIR", "evaluation_data")
    hf_token: str = os.getenv("HF_TOKEN", "").strip()
    hf_bart_model: str = os.getenv("HF_BART_MODEL", "facebook/bart-large-cnn").strip()
    cors_origins: tuple[str, ...] = _parse_cors_origins(os.getenv("CORS_ORIGINS", ""))
    default_max_depth: int = int(os.getenv("DEFAULT_MAX_DEPTH", "1"))
    default_max_pages: int = int(os.getenv("DEFAULT_MAX_PAGES", "15"))
    request_timeout_seconds: float = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "20.0"))
    crawl_delay_seconds: float = float(os.getenv("CRAWL_DELAY_SECONDS", "0.25"))
    max_retries: int = int(os.getenv("MAX_RETRIES", "2"))
    max_pdf_bytes: int = int(os.getenv("MAX_PDF_BYTES", "52428800"))
    bart_max_input_tokens: int = int(os.getenv("BART_MAX_INPUT_TOKENS", "1024"))
    enable_local_bart_fallback: bool = _parse_bool(os.getenv("ENABLE_LOCAL_BART_FALLBACK", ""), True)
    summarize_long_pdfs: bool = False
    allow_private_urls: bool = False
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )


def get_settings() -> Settings:
    """Return fresh settings reading current environment variables."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return Settings(
        database_path=_resolve_path("DATABASE_PATH", "data/pdf_registry.db"),
        downloads_dir=_resolve_path("DOWNLOADS_DIR", "downloads"),
        evaluation_dir=_resolve_path("EVALUATION_DIR", "evaluation_data"),
        hf_token=os.getenv("HF_TOKEN", "").strip(),
        hf_bart_model=os.getenv("HF_BART_MODEL", "facebook/bart-large-cnn").strip()
        or "facebook/bart-large-cnn",
        cors_origins=_parse_cors_origins(os.getenv("CORS_ORIGINS", "")),
        default_max_depth=int(os.getenv("DEFAULT_MAX_DEPTH", "1")),
        default_max_pages=int(os.getenv("DEFAULT_MAX_PAGES", "15")),
        request_timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "20.0")),
        crawl_delay_seconds=float(os.getenv("CRAWL_DELAY_SECONDS", "0.25")),
        max_retries=int(os.getenv("MAX_RETRIES", "2")),
        max_pdf_bytes=int(os.getenv("MAX_PDF_BYTES", "52428800")),
        bart_max_input_tokens=int(os.getenv("BART_MAX_INPUT_TOKENS", "1024")),
        enable_local_bart_fallback=_parse_bool(os.getenv("ENABLE_LOCAL_BART_FALLBACK", ""), True),
        summarize_long_pdfs=_parse_bool(os.getenv("SUMMARIZE_LONG_PDFS", ""), True),
        allow_private_urls=_parse_bool(os.getenv("ALLOW_PRIVATE_URLS", ""), False),
    )
