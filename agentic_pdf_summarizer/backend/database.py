"""SQLite persistence layer for PDF registry, workflow runs, events, and evaluations."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now_iso() -> str:
    """Return consistent UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class PDFDatabase:
    """SQLite database manager for persistent PDF deduplication, timestamps, and workflow state."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create tables and indexes if they do not already exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pdf_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pdf_url TEXT NOT NULL UNIQUE,
                    document_name TEXT NOT NULL,
                    source_page_url TEXT NOT NULL,
                    local_file_path TEXT,
                    sha256_checksum TEXT,
                    file_size_bytes INTEGER,
                    page_count INTEGER,
                    extracted_char_count INTEGER,
                    estimated_token_count INTEGER,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    downloaded_at TEXT,
                    processed_at TEXT,
                    download_status TEXT NOT NULL,
                    processing_status TEXT NOT NULL,
                    summary TEXT,
                    extracted_text TEXT,
                    error_message TEXT,
                    download_time_sec REAL,
                    extraction_time_sec REAL,
                    summarization_time_sec REAL,
                    total_time_sec REAL
                );

                CREATE INDEX IF NOT EXISTS idx_pdf_documents_url
                    ON pdf_documents(pdf_url);
                CREATE INDEX IF NOT EXISTS idx_pdf_documents_status
                    ON pdf_documents(download_status, processing_status);
                CREATE INDEX IF NOT EXISTS idx_pdf_documents_sha256
                    ON pdf_documents(sha256_checksum);

                CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id TEXT PRIMARY KEY,
                    website_url TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_stage TEXT NOT NULL,
                    stages_json TEXT NOT NULL,
                    overview_json TEXT,
                    documents_json TEXT,
                    crawled_pages_json TEXT,
                    error_message TEXT,
                    started_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS workflow_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT NOT NULL,
                    details_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_workflow_events_run
                    ON workflow_events(run_id, id);

                CREATE TABLE IF NOT EXISTS evaluation_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_name TEXT NOT NULL,
                    target_url TEXT,
                    metrics_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(pdf_documents)").fetchall()
            }
            if "extracted_text" not in columns:
                conn.execute("ALTER TABLE pdf_documents ADD COLUMN extracted_text TEXT")

    def get_by_url(self, pdf_url: str) -> dict[str, Any] | None:
        """Fetch an existing PDF document record by normalized unique URL."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pdf_documents WHERE pdf_url = ?",
                (pdf_url,),
            ).fetchone()
            return dict(row) if row else None

    def get_by_id(self, doc_id: int) -> dict[str, Any] | None:
        """Fetch an existing PDF document record by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pdf_documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            return dict(row) if row else None

    def find_completed_by_sha256(self, sha256_checksum: str, exclude_url: str) -> dict[str, Any] | None:
        """Optional safeguard: find another completed record with identical SHA-256 content."""
        if not sha256_checksum:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM pdf_documents
                WHERE sha256_checksum = ?
                  AND pdf_url != ?
                  AND processing_status = 'Completed'
                  AND summary IS NOT NULL
                LIMIT 1
                """,
                (sha256_checksum, exclude_url),
            ).fetchone()
            return dict(row) if row else None

    def upsert_discovered_pdf(
        self,
        pdf_url: str,
        document_name: str,
        source_page_url: str,
    ) -> dict[str, Any]:
        """Insert a newly discovered PDF or update last_seen_at for an existing one."""
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM pdf_documents WHERE pdf_url = ?",
                (pdf_url,),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE pdf_documents
                    SET last_seen_at = ?,
                        source_page_url = COALESCE(NULLIF(source_page_url, ''), ?)
                    WHERE pdf_url = ?
                    """,
                    (now, source_page_url, pdf_url),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO pdf_documents (
                        pdf_url, document_name, source_page_url,
                        first_seen_at, last_seen_at,
                        download_status, processing_status
                    ) VALUES (?, ?, ?, ?, ?, 'Pending', 'Pending')
                    """,
                    (pdf_url, document_name, source_page_url, now, now),
                )
            row = conn.execute(
                "SELECT * FROM pdf_documents WHERE pdf_url = ?",
                (pdf_url,),
            ).fetchone()
            return dict(row)

    def update_download_result(
        self,
        pdf_url: str,
        *,
        download_status: str,
        document_name: str | None = None,
        local_file_path: str | None = None,
        sha256_checksum: str | None = None,
        file_size_bytes: int | None = None,
        downloaded_at: str | None = None,
        download_time_sec: float | None = None,
        processing_status: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        """Update download outcome while preserving first_seen_at."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE pdf_documents
                SET document_name = COALESCE(?, document_name),
                    download_status = ?,
                    local_file_path = COALESCE(?, local_file_path),
                    sha256_checksum = COALESCE(?, sha256_checksum),
                    file_size_bytes = COALESCE(?, file_size_bytes),
                    downloaded_at = COALESCE(?, downloaded_at),
                    download_time_sec = COALESCE(?, download_time_sec),
                    processing_status = COALESCE(?, processing_status),
                    error_message = ?,
                    last_seen_at = ?
                WHERE pdf_url = ?
                """,
                (
                    document_name,
                    download_status,
                    local_file_path,
                    sha256_checksum,
                    file_size_bytes,
                    downloaded_at,
                    download_time_sec,
                    processing_status,
                    error_message,
                    utc_now_iso(),
                    pdf_url,
                ),
            )
            row = conn.execute(
                "SELECT * FROM pdf_documents WHERE pdf_url = ?",
                (pdf_url,),
            ).fetchone()
            return dict(row)

    def update_processing_result(
        self,
        pdf_url: str,
        *,
        processing_status: str,
        summary: str | None = None,
        extracted_text: str | None = None,
        processed_at: str | None = None,
        page_count: int | None = None,
        extracted_char_count: int | None = None,
        estimated_token_count: int | None = None,
        extraction_time_sec: float | None = None,
        summarization_time_sec: float | None = None,
        total_time_sec: float | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        """Update extraction and summarization result in SQLite."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE pdf_documents
                SET processing_status = ?,
                    summary = ?,
                    extracted_text = COALESCE(?, extracted_text),
                    processed_at = ?,
                    page_count = COALESCE(?, page_count),
                    extracted_char_count = COALESCE(?, extracted_char_count),
                    estimated_token_count = COALESCE(?, estimated_token_count),
                    extraction_time_sec = COALESCE(?, extraction_time_sec),
                    summarization_time_sec = COALESCE(?, summarization_time_sec),
                    total_time_sec = COALESCE(?, total_time_sec),
                    error_message = ?,
                    last_seen_at = ?
                WHERE pdf_url = ?
                """,
                (
                    processing_status,
                    summary,
                    extracted_text,
                    processed_at,
                    page_count,
                    extracted_char_count,
                    estimated_token_count,
                    extraction_time_sec,
                    summarization_time_sec,
                    total_time_sec,
                    error_message,
                    utc_now_iso(),
                    pdf_url,
                ),
            )
            row = conn.execute(
                "SELECT * FROM pdf_documents WHERE pdf_url = ?",
                (pdf_url,),
            ).fetchone()
            return dict(row)

    def list_documents(
        self,
        limit: int = 200,
        offset: int = 0,
        *,
        processing_status: str | None = None,
        download_status: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return stored PDF documents ordered by most recently seen, with optional filtering."""
        clauses: list[str] = []
        params: list[Any] = []
        if processing_status:
            clauses.append("processing_status = ?")
            params.append(processing_status)
        if download_status:
            clauses.append("download_status = ?")
            params.append(download_status)
        if search:
            clauses.append("(LOWER(document_name) LIKE ? OR LOWER(pdf_url) LIKE ?)")
            term = f"%{search.strip().lower()}%"
            params.extend([term, term])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT
                id, pdf_url, document_name, source_page_url, local_file_path,
                sha256_checksum, file_size_bytes, page_count, extracted_char_count,
                estimated_token_count, first_seen_at, last_seen_at, downloaded_at,
                processed_at, download_status, processing_status, summary, error_message,
                download_time_sec, extraction_time_sec, summarization_time_sec, total_time_sec
            FROM pdf_documents
            {where_sql}
            ORDER BY last_seen_at DESC, id DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def list_documents_for_evaluation(self) -> list[dict[str, Any]]:
        """Return saved source text and summaries for completed documents."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, pdf_url, document_name, summary, extracted_text, local_file_path
                FROM pdf_documents
                WHERE processing_status = 'Completed' AND summary IS NOT NULL
                ORDER BY last_seen_at DESC, id DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def save_extracted_text(self, pdf_url: str, extracted_text: str) -> None:
        """Persist extracted source text for evaluation without altering processing status."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE pdf_documents
                SET extracted_text = ?, extracted_char_count = ?
                WHERE pdf_url = ?
                """,
                (extracted_text, len(extracted_text), pdf_url),
            )

    def get_document_stats(self) -> dict[str, int]:
        """Return aggregate counts from pdf_documents."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN download_status = 'Success' THEN 1 ELSE 0 END) AS downloaded,
                    SUM(CASE WHEN processing_status = 'Completed' THEN 1 ELSE 0 END) AS completed,
                    SUM(CASE WHEN processing_status LIKE '%Failed%' OR processing_status LIKE 'Skipped%' OR download_status LIKE '%Failed%' OR download_status = 'Invalid PDF' THEN 1 ELSE 0 END) AS failed
                FROM pdf_documents
                """
            ).fetchone()
            return {
                "total": row["total"] or 0,
                "downloaded": row["downloaded"] or 0,
                "completed": row["completed"] or 0,
                "failed": row["failed"] or 0,
            }

    # --- Workflow Run & Event Tracking ---

    DEFAULT_STAGES = [
        {"key": "website_crawling", "label": "Website Crawling", "status": "Pending"},
        {"key": "pdf_discovery", "label": "PDF Link Discovery", "status": "Pending"},
        {"key": "pdf_validation", "label": "PDF Validation", "status": "Pending"},
        {"key": "duplicate_detection", "label": "Duplicate Detection", "status": "Pending"},
        {"key": "downloading", "label": "PDF Download", "status": "Pending"},
        {"key": "text_extraction", "label": "Text Extraction", "status": "Pending"},
        {"key": "ai_summarization", "label": "AI Summarization", "status": "Pending"},
        {"key": "database_storage", "label": "Database Storage", "status": "Pending"},
    ]

    def create_workflow_run(self, website_url: str, mode: str = "process", run_id: str | None = None) -> str:
        """Create a new workflow run record and return its run_id."""
        rid = run_id or str(uuid.uuid4())
        stages = [dict(s) for s in self.DEFAULT_STAGES]
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    run_id, website_url, mode, status, current_stage,
                    stages_json, started_at
                ) VALUES (?, ?, ?, 'Running', 'website_crawling', ?, ?)
                """,
                (rid, website_url, mode, json.dumps(stages), now),
            )
        return rid

    def update_stage(
        self,
        run_id: str,
        stage_key: str,
        status: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Update stage status in workflow_runs and append an event log entry."""
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT stages_json FROM workflow_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if not row:
                return
            stages = json.loads(row["stages_json"])
            for s in stages:
                if s["key"] == stage_key:
                    s["status"] = status
                    break
            conn.execute(
                """
                UPDATE workflow_runs
                SET current_stage = ?,
                    stages_json = ?
                WHERE run_id = ?
                """,
                (stage_key, json.dumps(stages), run_id),
            )
            conn.execute(
                """
                INSERT INTO workflow_events (run_id, stage, status, message, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    stage_key,
                    status,
                    message,
                    json.dumps(details) if details else None,
                    now,
                ),
            )

    def complete_workflow_run(
        self,
        run_id: str,
        *,
        status: str,
        overview: dict[str, Any] | None = None,
        documents: list[dict[str, Any]] | None = None,
        crawled_pages: list[str] | None = None,
        error_message: str | None = None,
    ) -> None:
        """Finalize workflow_runs with execution summary and document results."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE workflow_runs
                SET status = ?,
                    overview_json = ?,
                    documents_json = ?,
                    crawled_pages_json = ?,
                    error_message = ?,
                    completed_at = ?
                WHERE run_id = ?
                """,
                (
                    status,
                    json.dumps(overview) if overview is not None else None,
                    json.dumps(documents) if documents is not None else None,
                    json.dumps(crawled_pages) if crawled_pages is not None else None,
                    error_message,
                    utc_now_iso(),
                    run_id,
                ),
            )

    def get_workflow_run(self, run_id: str) -> dict[str, Any] | None:
        """Return workflow run state and all emitted events."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workflow_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if not row:
                return None
            events = conn.execute(
                "SELECT * FROM workflow_events WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
            data = dict(row)
            data["stages"] = json.loads(data.pop("stages_json"))
            data["overview"] = json.loads(data.pop("overview_json")) if data.get("overview_json") else None
            data["documents"] = json.loads(data.pop("documents_json")) if data.get("documents_json") else []
            data["crawled_pages"] = json.loads(data.pop("crawled_pages_json")) if data.get("crawled_pages_json") else []
            data["events"] = [
                {
                    "id": e["id"],
                    "stage": e["stage"],
                    "status": e["status"],
                    "message": e["message"],
                    "details": json.loads(e["details_json"]) if e["details_json"] else None,
                    "created_at": e["created_at"],
                }
                for e in events
            ]
            return data

    def list_workflow_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """List recent workflow runs."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM workflow_runs ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
            results = []
            for row in rows:
                data = dict(row)
                data["stages"] = json.loads(data.pop("stages_json"))
                data["overview"] = json.loads(data.pop("overview_json")) if data.get("overview_json") else None
                data["documents"] = json.loads(data.pop("documents_json")) if data.get("documents_json") else []
                data["crawled_pages"] = json.loads(data.pop("crawled_pages_json")) if data.get("crawled_pages_json") else []
                results.append(data)
            return results

    def save_evaluation_report(
        self,
        report_name: str,
        target_url: str | None,
        metrics: dict[str, Any],
    ) -> dict[str, Any]:
        """Persist an evaluation report in SQLite."""
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO evaluation_reports (report_name, target_url, metrics_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (report_name, target_url, json.dumps(metrics), now),
            )
            return {
                "id": cur.lastrowid,
                "report_name": report_name,
                "target_url": target_url,
                "metrics": metrics,
                "created_at": now,
            }

    def get_latest_evaluation_report(self) -> dict[str, Any] | None:
        """Retrieve the latest evaluation report, if any."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evaluation_reports ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "report_name": row["report_name"],
                "target_url": row["target_url"],
                "metrics": json.loads(row["metrics_json"]),
                "created_at": row["created_at"],
            }

    def reset_registry(self) -> dict[str, int]:
        """Clear all stored PDF documents, workflow runs/events, and evaluation reports."""
        with self._connect() as conn:
            events = conn.execute("DELETE FROM workflow_events").rowcount
            runs = conn.execute("DELETE FROM workflow_runs").rowcount
            docs = conn.execute("DELETE FROM pdf_documents").rowcount
            evals = conn.execute("DELETE FROM evaluation_reports").rowcount
        return {
            "workflow_events": events,
            "workflow_runs": runs,
            "pdf_documents": docs,
            "evaluation_reports": evals,
        }
