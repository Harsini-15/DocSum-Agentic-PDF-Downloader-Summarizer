"""LangGraph agentic workflow coordinating crawling, SQLite deduplication, downloading, extraction, and BART summarization."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph

from backend.config import Settings, get_settings
from backend.crawler import BFSCrawler
from backend.database import PDFDatabase, utc_now_iso
from backend.downloader import PDFDownloader
from backend.extractor import PDFTextExtractor
from backend.summarizer import BARTSummarizer


class WorkflowState(TypedDict, total=False):
    run_id: str
    source_mode: str  # "crawl", "manual_url", "manual_upload"
    seed_pdfs: list[dict[str, Any]]
    website_url: str
    max_depth: int
    max_pages: int
    dynamic_bfs: bool
    crawled_page_urls: list[str]
    blocked_page_urls: list[str]
    discovered_pdf_urls: list[dict[str, Any]]
    valid_pdf_urls: list[str]
    existing_pdf_records: dict[str, dict[str, Any]]
    newly_discovered_pdfs: list[dict[str, Any]]
    pending_queue: list[dict[str, Any]]
    current_pdf: dict[str, Any] | None
    current_route: str
    current_download_result: dict[str, Any] | None
    current_extraction_result: dict[str, Any] | None
    current_summary_result: dict[str, Any] | None
    download_statuses: dict[str, str]
    extracted_text_status: dict[str, str]
    summary_status: dict[str, str]
    final_document_results: list[dict[str, Any]]
    error_information: list[dict[str, Any]]
    blocked_by_protection: bool
    crawl_time_sec: float
    overview: dict[str, Any]


class AgenticPDFWorkflow:
    """Encapsulates the LangGraph StateGraph for DocSum."""

    def __init__(
        self,
        *,
        db: PDFDatabase,
        settings: Settings | None = None,
        http_client: httpx.Client | None = None,
        hf_client: Any | None = None,
        hf_token_override: str | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.crawler = BFSCrawler(
            settings=self.settings,
            client=http_client,
        )
        self.downloader = PDFDownloader(settings=self.settings, client=http_client)
        self.extractor = PDFTextExtractor(settings=self.settings)
        self.summarizer = BARTSummarizer(
            settings=self.settings,
            client=hf_client,
            hf_token_override=hf_token_override,
        )
        self.graph = self._build_graph()

    def _emit(
        self,
        state: WorkflowState,
        stage_key: str,
        status: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        run_id = state.get("run_id")
        if run_id:
            self.db.update_stage(run_id, stage_key, status, message, details)

    # --- LangGraph Nodes ---

    def _crawl_website_node(self, state: WorkflowState) -> dict[str, Any]:
        """Run BFS website crawling or route manual PDF inputs directly to discovery.

        What it does: Crawls website_url using BFSCrawler unless source_mode is manual_url/manual_upload.
        Why it is needed: Discovers PDF links dynamically while supporting manual fallback inputs cleanly.
        Input: WorkflowState with website_url or seed_pdfs.
        Output: State update with crawled_page_urls, blocked_page_urls, discovered_pdf_urls, and errors.
        """
        source_mode = state.get("source_mode", "crawl")
        if source_mode in {"manual_url", "manual_upload"}:
            seed_pdfs = list(state.get("seed_pdfs", []))
            skip_msg = (
                "Skipped website crawling: direct manual PDF URL submitted."
                if source_mode == "manual_url"
                else "Skipped website crawling: local PDF file uploaded directly."
            )
            self._emit(state, "website_crawling", "Skipped", skip_msg)
            self._emit(
                state,
                "pdf_discovery",
                "Completed",
                f"Prepared {len(seed_pdfs)} manual PDF input(s) for validation and processing.",
                {"discovered_count": len(seed_pdfs)},
            )
            return {
                "crawled_page_urls": [],
                "blocked_page_urls": [],
                "discovered_pdf_urls": seed_pdfs,
                "error_information": [],
                "blocked_by_protection": False,
                "crawl_time_sec": 0.0,
            }

        self._emit(state, "website_crawling", "Running", f"Starting BFS crawl on {state['website_url']}")
        try:
            crawl_res = self.crawler.crawl(
                state["website_url"],
                max_depth=state.get("max_depth"),
                max_pages=state.get("max_pages"),
                dynamic_bfs=state.get("dynamic_bfs", True),
            )
        except ValueError as exc:
            self._emit(state, "website_crawling", "Failed", str(exc))
            return {
                "crawled_page_urls": [],
                "blocked_page_urls": [],
                "discovered_pdf_urls": [],
                "error_information": [{"stage": "website_crawling", "message": str(exc)}],
                "blocked_by_protection": False,
                "crawl_time_sec": 0.0,
            }

        crawl_errors = [
            {
                "stage": "website_crawling",
                "url": err.url,
                "error_type": err.error_type,
                "status_code": err.status_code,
                "message": err.message,
            }
            for err in crawl_res.errors
        ]

        if crawl_res.blocked_by_protection and not crawl_res.discovered_pdfs:
            block_msg = (
                next(
                    (e["message"] for e in crawl_errors if e.get("error_type") == "BLOCKED_403"),
                    None,
                )
                or (crawl_errors[0]["message"] if crawl_errors else None)
                or "BLOCKED_403: Target site blocked automated crawling (HTTP 403)."
            )
            self._emit(
                state,
                "website_crawling",
                "Blocked",
                block_msg,
                {
                    "pages_visited": len(crawl_res.crawled_pages),
                    "blocked_pages": len(crawl_res.blocked_pages),
                },
            )
            self._emit(
                state,
                "pdf_discovery",
                "Skipped",
                "PDF discovery skipped because target website blocked crawling (HTTP 403).",
            )
        else:
            self._emit(
                state,
                "website_crawling",
                "Completed",
                f"Crawled {len(crawl_res.crawled_pages)} accessible page(s) in {crawl_res.crawl_time_sec:.2f}s.",
                {
                    "pages_visited": len(crawl_res.crawled_pages),
                    "blocked_pages": len(crawl_res.blocked_pages),
                },
            )
            discovery_msg = (
                f"Discovered {len(crawl_res.discovered_pdfs)} candidate PDF link(s) across {crawl_res.candidate_links_checked} checked link(s)."
                if crawl_res.discovered_pdfs
                else f"0 PDF links discovered across {len(crawl_res.crawled_pages)} crawled page(s)."
            )
            self._emit(
                state,
                "pdf_discovery",
                "Completed",
                discovery_msg,
                {"discovered_count": len(crawl_res.discovered_pdfs)},
            )

        discovered_dicts = [
            {
                "pdf_url": d.pdf_url,
                "document_name": d.document_name,
                "source_page_url": d.source_page_url,
                "discovery_method": d.discovery_method,
                "content_type": d.content_type,
                "http_status": d.http_status,
            }
            for d in crawl_res.discovered_pdfs
        ]

        return {
            "crawled_page_urls": crawl_res.crawled_pages,
            "blocked_page_urls": crawl_res.blocked_pages,
            "discovered_pdf_urls": discovered_dicts,
            "error_information": crawl_errors,
            "blocked_by_protection": crawl_res.blocked_by_protection,
            "crawl_time_sec": crawl_res.crawl_time_sec,
        }

    def _check_registry_node(self, state: WorkflowState) -> dict[str, Any]:
        """Check SQLite for duplicate PDFs and decide reuse vs download vs retry.

        What it does: Queries pdf_documents by normalized unique pdf_url and updates last_seen_at.
        Why it is needed: Prevents repeated downloading and re-summarization of completed PDFs.
        Input: WorkflowState with discovered_pdf_urls.
        Output: State update with pending_queue actions and existing/new classification counts.
        """
        self._emit(state, "pdf_validation", "Running", "Validating discovered PDF metadata and candidate URLs.")
        self._emit(state, "duplicate_detection", "Running", "Checking SQLite registry for previously processed PDFs.")
        discovered = state.get("discovered_pdf_urls", [])
        source_mode = state.get("source_mode", "crawl")
        existing_records: dict[str, dict[str, Any]] = {}
        newly_discovered: list[dict[str, Any]] = []
        pending_queue: list[dict[str, Any]] = []

        for item in discovered:
            pdf_url = item["pdf_url"]
            existing = self.db.get_by_url(pdf_url)
            record = self.db.upsert_discovered_pdf(
                pdf_url=pdf_url,
                document_name=item["document_name"],
                source_page_url=item["source_page_url"],
            )

            # For manual uploads, persist local file metadata immediately when not already completed
            if source_mode == "manual_upload" and not (
                existing is not None
                and record.get("processing_status") == "Completed"
                and record.get("summary")
            ):
                record = self.db.update_download_result(
                    pdf_url,
                    download_status="Success",
                    document_name=item["document_name"],
                    local_file_path=item.get("local_file_path"),
                    sha256_checksum=item.get("sha256_checksum"),
                    file_size_bytes=item.get("file_size_bytes"),
                    downloaded_at=utc_now_iso(),
                    download_time_sec=0.0,
                    processing_status="Downloaded",
                    error_message=None,
                )

            if existing is not None:
                existing_records[pdf_url] = record
                local_path = record.get("local_file_path")
                file_exists = bool(local_path and Path(local_path).exists())
                if (
                    record.get("download_status") == "Success"
                    and record.get("processing_status") == "Completed"
                    and record.get("summary")
                ):
                    item_action = "reuse_existing"
                elif record.get("download_status") == "Success" and file_exists:
                    item_action = "retry_processing"
                else:
                    item_action = "download_and_process"
            else:
                newly_discovered.append(item)
                if source_mode == "manual_upload":
                    item_action = "retry_processing"
                else:
                    item_action = "download_and_process"

            pending_queue.append({**item, "_action": item_action, "_db_record": record})

        reused_candidates = sum(1 for x in pending_queue if x["_action"] == "reuse_existing")
        new_or_retry = len(pending_queue) - reused_candidates

        self._emit(
            state,
            "duplicate_detection",
            "Completed",
            f"Duplicate check: {reused_candidates} completed PDF(s) reused, {new_or_retry} new/retryable PDF(s) queued.",
            {"existing": len(existing_records), "reused": reused_candidates, "new": len(newly_discovered)},
        )

        # Initialize downstream stage statuses cleanly
        if source_mode == "manual_upload":
            self._emit(state, "downloading", "Skipped", "Local PDF file was uploaded directly by user.")
        elif not any(x["_action"] == "download_and_process" for x in pending_queue):
            self._emit(state, "downloading", "Skipped", "All discovered PDFs were already downloaded.")

        if all(x["_action"] == "reuse_existing" for x in pending_queue):
            self._emit(state, "pdf_validation", "Completed", "All PDFs matched previously validated records in SQLite.")
            self._emit(state, "text_extraction", "Skipped", "All discovered PDFs already have stored summaries.")
            self._emit(state, "ai_summarization", "Skipped", "Reusing stored summaries for all discovered PDFs.")

        return {
            "existing_pdf_records": existing_records,
            "newly_discovered_pdfs": newly_discovered,
            "pending_queue": pending_queue,
            "valid_pdf_urls": [],
            "download_statuses": {},
            "extracted_text_status": {},
            "summary_status": {},
            "final_document_results": [],
        }

    def _select_next_pdf_node(self, state: WorkflowState) -> dict[str, Any]:
        queue = list(state.get("pending_queue", []))
        if not queue:
            return {
                "current_pdf": None,
                "current_route": "queue_empty",
                "current_download_result": None,
                "current_extraction_result": None,
                "current_summary_result": None,
            }
        nxt = queue.pop(0)
        return {
            "pending_queue": queue,
            "current_pdf": nxt,
            "current_route": nxt["_action"],
            "current_download_result": None,
            "current_extraction_result": None,
            "current_summary_result": None,
        }

    def _reuse_existing_node(self, state: WorkflowState) -> dict[str, Any]:
        item = state["current_pdf"]
        assert item is not None
        record = item["_db_record"]
        pdf_url = item["pdf_url"]

        valid_urls = list(state.get("valid_pdf_urls", []))
        if pdf_url not in valid_urls:
            valid_urls.append(pdf_url)

        dl_statuses = dict(state.get("download_statuses", {}))
        dl_statuses[pdf_url] = "Previously downloaded"

        ext_statuses = dict(state.get("extracted_text_status", {}))
        ext_statuses[pdf_url] = "Previously extracted"

        sum_statuses = dict(state.get("summary_status", {}))
        sum_statuses[pdf_url] = "Reused existing summary"

        results = list(state.get("final_document_results", []))
        results.append(
            {
                "id": record["id"],
                "document_name": record["document_name"],
                "source_url": pdf_url,
                "source_page_url": record["source_page_url"],
                "download_status": "Previously downloaded",
                "processing_status": "Reused existing summary",
                "summary": record["summary"],
                "error_message": None,
                "first_seen_at": record["first_seen_at"],
                "last_seen_at": record["last_seen_at"],
                "downloaded_at": record["downloaded_at"],
                "processed_at": record["processed_at"],
                "page_count": record.get("page_count"),
                "sha256_checksum": record.get("sha256_checksum"),
                "is_reused": True,
                "processing_time_sec": 0.0,
            }
        )
        return {
            "valid_pdf_urls": valid_urls,
            "download_statuses": dl_statuses,
            "extracted_text_status": ext_statuses,
            "summary_status": sum_statuses,
            "final_document_results": results,
        }

    def _download_pdf_node(self, state: WorkflowState) -> dict[str, Any]:
        item = state["current_pdf"]
        assert item is not None
        pdf_url = item["pdf_url"]

        self._emit(state, "downloading", "Running", f"Downloading and validating {item['document_name']}")
        outcome = self.downloader.validate_and_download(
            pdf_url,
            suggested_name=item["document_name"],
        )

        dl_statuses = dict(state.get("download_statuses", {}))
        dl_statuses[pdf_url] = outcome.download_status

        valid_urls = list(state.get("valid_pdf_urls", []))
        if outcome.is_valid_pdf and pdf_url not in valid_urls:
            valid_urls.append(pdf_url)

        if outcome.is_valid_pdf:
            self.db.update_download_result(
                pdf_url,
                download_status="Success",
                document_name=outcome.document_name,
                local_file_path=outcome.local_file_path,
                sha256_checksum=outcome.sha256_checksum,
                file_size_bytes=outcome.file_size_bytes,
                downloaded_at=outcome.downloaded_at,
                download_time_sec=outcome.download_time_sec,
                processing_status="Downloaded",
                error_message=None,
            )
            route = "download_succeeded"
        else:
            proc_status = "Invalid PDF" if outcome.download_status == "Invalid PDF" else "Download failed"
            self.db.update_download_result(
                pdf_url,
                download_status=outcome.download_status,
                download_time_sec=outcome.download_time_sec,
                processing_status=proc_status,
                error_message=outcome.error_message,
            )
            route = "invalid_pdf" if outcome.download_status == "Invalid PDF" else "download_failed"

        return {
            "valid_pdf_urls": valid_urls,
            "download_statuses": dl_statuses,
            "current_route": route,
            "current_download_result": {
                "download_status": outcome.download_status,
                "document_name": outcome.document_name,
                "local_file_path": outcome.local_file_path,
                "sha256_checksum": outcome.sha256_checksum,
                "downloaded_at": outcome.downloaded_at,
                "download_time_sec": outcome.download_time_sec,
                "error_message": outcome.error_message,
            },
        }

    def _extract_text_node(self, state: WorkflowState) -> dict[str, Any]:
        item = state["current_pdf"]
        assert item is not None
        pdf_url = item["pdf_url"]
        dl_res = state.get("current_download_result")
        db_rec = item["_db_record"]

        # When retrying processing of an already downloaded file, mark valid & reuse local path
        valid_urls = list(state.get("valid_pdf_urls", []))
        if pdf_url not in valid_urls:
            valid_urls.append(pdf_url)

        local_path = (dl_res or {}).get("local_file_path") or db_rec.get("local_file_path")
        doc_name = (dl_res or {}).get("document_name") or db_rec.get("document_name") or item["document_name"]

        self._emit(state, "text_extraction", "Running", f"Extracting text from {doc_name}")
        ext_outcome = self.extractor.extract(local_path)

        ext_statuses = dict(state.get("extracted_text_status", {}))
        ext_statuses[pdf_url] = ext_outcome.status

        return {
            "valid_pdf_urls": valid_urls,
            "extracted_text_status": ext_statuses,
            "current_route": ext_outcome.status,
            "current_extraction_result": {
                "status": ext_outcome.status,
                "extracted_text": ext_outcome.extracted_text,
                "title": ext_outcome.title,
                "page_count": ext_outcome.page_count,
                "char_count": ext_outcome.char_count,
                "estimated_token_count": ext_outcome.estimated_token_count,
                "extraction_time_sec": ext_outcome.extraction_time_sec,
                "error_message": ext_outcome.error_message,
                "document_name": doc_name,
            },
        }

    def _summarize_pdf_node(self, state: WorkflowState) -> dict[str, Any]:
        item = state["current_pdf"]
        assert item is not None
        pdf_url = item["pdf_url"]
        ext_res = state["current_extraction_result"]
        assert ext_res is not None
        doc_name = ext_res["document_name"]

        self._emit(state, "ai_summarization", "Running", f"Generating BART summary for {doc_name}")
        sum_outcome = self.summarizer.summarize(
            extracted_text=ext_res["extracted_text"],
            document_name=doc_name,
            metadata_title=ext_res.get("title"),
        )

        sum_statuses = dict(state.get("summary_status", {}))
        sum_statuses[pdf_url] = "Completed" if sum_outcome.success else "Summarization failed"

        return {
            "summary_status": sum_statuses,
            "current_route": "summarization_succeeded" if sum_outcome.success else "summarization_failed",
            "current_summary_result": {
                "success": sum_outcome.success,
                "summary": sum_outcome.summary,
                "summarization_time_sec": sum_outcome.summarization_time_sec,
                "error_message": sum_outcome.error_message,
            },
        }

    def _persist_success_node(self, state: WorkflowState) -> dict[str, Any]:
        item = state["current_pdf"]
        assert item is not None
        pdf_url = item["pdf_url"]
        dl_res = state.get("current_download_result")
        ext_res = state.get("current_extraction_result") or {}
        sum_res = state.get("current_summary_result") or {}

        dl_time = float((dl_res or {}).get("download_time_sec") or 0.0)
        ext_time = float(ext_res.get("extraction_time_sec") or 0.0)
        sum_time = float(sum_res.get("summarization_time_sec") or 0.0)
        total_time = round(dl_time + ext_time + sum_time, 4)

        self._emit(state, "database_storage", "Running", f"Saving summary and metadata for {ext_res.get('document_name')}")
        saved = self.db.update_processing_result(
            pdf_url,
            processing_status="Completed",
            summary=sum_res.get("summary"),
            extracted_text=ext_res.get("extracted_text"),
            processed_at=utc_now_iso(),
            page_count=ext_res.get("page_count"),
            extracted_char_count=ext_res.get("char_count"),
            estimated_token_count=ext_res.get("estimated_token_count"),
            extraction_time_sec=ext_time,
            summarization_time_sec=sum_time,
            total_time_sec=total_time,
            error_message=None,
        )

        download_display = "Success" if dl_res else "Previously downloaded"
        results = list(state.get("final_document_results", []))
        results.append(
            {
                "id": saved["id"],
                "document_name": saved["document_name"],
                "source_url": pdf_url,
                "source_page_url": saved["source_page_url"],
                "download_status": download_display,
                "processing_status": "Completed",
                "summary": saved["summary"],
                "error_message": None,
                "first_seen_at": saved["first_seen_at"],
                "last_seen_at": saved["last_seen_at"],
                "downloaded_at": saved["downloaded_at"],
                "processed_at": saved["processed_at"],
                "page_count": saved.get("page_count"),
                "sha256_checksum": saved.get("sha256_checksum"),
                "is_reused": False,
                "processing_time_sec": total_time,
            }
        )
        return {"final_document_results": results}

    def _record_failure_node(self, state: WorkflowState) -> dict[str, Any]:
        item = state["current_pdf"]
        assert item is not None
        pdf_url = item["pdf_url"]
        route = state.get("current_route", "failed")
        dl_res = state.get("current_download_result")
        ext_res = state.get("current_extraction_result")
        sum_res = state.get("current_summary_result")
        db_rec = item["_db_record"]

        status_map = {
            "invalid_pdf": "Invalid PDF",
            "download_failed": "Download failed",
            "extraction_failed": "Text extraction failed",
            "empty_or_scanned": "Skipped - No usable extractable text",
            "exceeds_input_limit": "Skipped - Exceeds BART input limit",
            "summarization_failed": "Summarization failed",
        }
        processing_status = status_map.get(route, "Failed")
        error_msg = (
            (sum_res or {}).get("error_message")
            or (ext_res or {}).get("error_message")
            or (dl_res or {}).get("error_message")
            or "Document processing failed."
        )

        dl_time = float((dl_res or {}).get("download_time_sec") or 0.0)
        ext_time = float((ext_res or {}).get("extraction_time_sec") or 0.0)
        sum_time = float((sum_res or {}).get("summarization_time_sec") or 0.0)
        total_time = round(dl_time + ext_time + sum_time, 4)

        saved = self.db.update_processing_result(
            pdf_url,
            processing_status=processing_status,
            summary=None,
            processed_at=None,
            page_count=(ext_res or {}).get("page_count"),
            extracted_char_count=(ext_res or {}).get("char_count"),
            estimated_token_count=(ext_res or {}).get("estimated_token_count"),
            extraction_time_sec=ext_time if ext_res else None,
            summarization_time_sec=sum_time if sum_res else None,
            total_time_sec=total_time,
            error_message=error_msg,
        )

        errors = list(state.get("error_information", []))
        errors.append({"stage": route, "pdf_url": pdf_url, "message": error_msg})

        results = list(state.get("final_document_results", []))
        download_display = (
            (dl_res or {}).get("download_status")
            or ("Previously downloaded" if db_rec.get("download_status") == "Success" else saved["download_status"])
        )
        results.append(
            {
                "id": saved["id"],
                "document_name": saved["document_name"],
                "source_url": pdf_url,
                "source_page_url": saved["source_page_url"],
                "download_status": download_display,
                "processing_status": processing_status,
                "summary": None,
                "error_message": error_msg,
                "first_seen_at": saved["first_seen_at"],
                "last_seen_at": saved["last_seen_at"],
                "downloaded_at": saved["downloaded_at"],
                "processed_at": saved["processed_at"],
                "page_count": saved.get("page_count"),
                "sha256_checksum": saved.get("sha256_checksum"),
                "is_reused": False,
                "processing_time_sec": total_time,
            }
        )
        return {
            "final_document_results": results,
            "error_information": errors,
        }

    def _finalize_workflow_node(self, state: WorkflowState) -> dict[str, Any]:
        docs = state.get("final_document_results", [])
        discovered = state.get("discovered_pdf_urls", [])
        valid_urls = state.get("valid_pdf_urls", [])
        blocked = state.get("blocked_by_protection", False)
        errors = state.get("error_information", [])

        reused_count = sum(1 for d in docs if d.get("is_reused"))
        new_downloaded_count = sum(1 for d in docs if d.get("download_status") == "Success")
        completed_count = sum(1 for d in docs if d.get("processing_status") in {"Completed", "Reused existing summary"})
        failed_count = sum(
            1
            for d in docs
            if d.get("processing_status") not in {"Completed", "Reused existing summary"}
        )

        # Update downstream stage indicators cleanly based on actual execution
        if not discovered:
            for stage_key in (
                "pdf_validation",
                "duplicate_detection",
                "downloading",
                "text_extraction",
                "ai_summarization",
                "database_storage",
            ):
                self._emit(state, stage_key, "Skipped", "No PDF links were available to process.")
            if blocked:
                msg = (
                    next((e["message"] for e in errors if e.get("error_type") == "BLOCKED_403"), None)
                    or (errors[0]["message"] if errors else "BLOCKED_403: Crawling was blocked by the target website.")
                )
                self._emit(state, "website_crawling", "Blocked", msg)
        else:
            if valid_urls:
                self._emit(
                    state,
                    "pdf_validation",
                    "Completed",
                    f"Validated {len(valid_urls)} PDF document(s) (%PDF- signature verified).",
                )
            elif any(d.get("download_status") == "Invalid PDF" for d in docs):
                self._emit(
                    state,
                    "pdf_validation",
                    "Failed",
                    "Discovered candidate URLs failed PDF header / %PDF- signature validation.",
                )
            else:
                self._emit(
                    state,
                    "pdf_validation",
                    "Failed",
                    "Candidate PDF validation could not complete due to download errors.",
                )

            if state.get("source_mode") == "manual_upload":
                self._emit(state, "downloading", "Skipped", "Local PDF file uploaded directly by user.")
            elif new_downloaded_count > 0:
                self._emit(state, "downloading", "Completed", f"Downloaded {new_downloaded_count} new PDF(s).")
            elif any(d.get("download_status") in {"Failed", "Invalid PDF"} for d in docs):
                self._emit(state, "downloading", "Failed", "New candidate PDF download(s) failed validation or download.")
            elif reused_count > 0:
                self._emit(state, "downloading", "Skipped", "All discovered PDFs were previously downloaded.")

            if any(d.get("processing_status") == "Completed" for d in docs):
                self._emit(state, "text_extraction", "Completed", "PDF text extraction finished.")
                self._emit(state, "ai_summarization", "Completed", "BART summarization finished.")
            elif any(d.get("processing_status") == "Summarization failed" for d in docs):
                self._emit(state, "text_extraction", "Completed", "PDF text extraction finished.")
                self._emit(state, "ai_summarization", "Failed", "BART summarization failed for extracted documents.")
            elif any(
                d.get("processing_status") in {
                    "Text extraction failed",
                    "Skipped - No usable extractable text",
                    "Skipped - Exceeds BART input limit",
                }
                for d in docs
            ):
                self._emit(state, "text_extraction", "Completed", "Extraction completed with document-level exclusions/errors.")
                self._emit(state, "ai_summarization", "Skipped", "No documents eligible for BART summarization.")
            elif reused_count == len(docs):
                self._emit(state, "text_extraction", "Skipped", "Reused previously extracted PDFs.")
                self._emit(state, "ai_summarization", "Skipped", "Reused previously generated summaries.")
            else:
                self._emit(state, "text_extraction", "Skipped", "No downloaded PDFs reached text extraction.")
                self._emit(state, "ai_summarization", "Skipped", "No extracted text reached summarization.")

            self._emit(
                state,
                "database_storage",
                "Completed",
                f"Persisted {len(docs)} document record(s) in SQLite ({completed_count} completed/reused, {failed_count} failed/skipped).",
            )

        overview = {
            "website_url": state["website_url"],
            "pages_crawled": len(state.get("crawled_page_urls", [])),
            "blocked_pages": len(state.get("blocked_page_urls", [])),
            "total_pdfs_found": len(discovered),
            "valid_pdfs": len(valid_urls),
            "new_pdfs_downloaded": new_downloaded_count,
            "new_pdfs_processed": sum(1 for d in docs if d.get("processing_status") == "Completed"),
            "previous_pdfs_reused": reused_count,
            "successfully_processed_pdfs": completed_count,
            "failed_pdfs": failed_count,
            "blocked_by_protection": blocked,
            "crawl_time_sec": state.get("crawl_time_sec", 0.0),
        }
        return {"overview": overview}

    # --- Conditional Routers (11 Required Paths) ---

    @staticmethod
    def _route_after_crawl(state: WorkflowState) -> str:
        if not state.get("discovered_pdf_urls"):
            return "no_pdfs"  # Path 1: No PDF links found
        return "has_pdfs"

    @staticmethod
    def _route_next_pdf(state: WorkflowState) -> str:
        route = state.get("current_route")
        if route == "queue_empty":
            return "queue_empty"
        if route == "reuse_existing":
            return "existing_pdf"  # Path 2: Existing PDF found
        if route == "retry_processing":
            return "retry_extraction"  # Retry processing without re-downloading
        return "new_pdf"  # Path 3: New PDF discovered (or download retry)

    @staticmethod
    def _route_after_download(state: WorkflowState) -> str:
        route = state.get("current_route")
        if route == "invalid_pdf":
            return "invalid_pdf"  # Path 4: Invalid PDF
        if route == "download_failed":
            return "download_failed"  # Path 5: Download failure
        return "download_succeeded"  # Path 6: Successful download

    @staticmethod
    def _route_after_extraction(state: WorkflowState) -> str:
        route = state.get("current_route")
        if route == "extraction_failed":
            return "extraction_failed"  # Path 7: Text extraction failure
        if route == "empty_or_scanned":
            return "empty_or_scanned"  # Path 8: Empty or scanned PDF
        if route == "exceeds_input_limit":
            return "exceeds_input_limit"  # Path 9: Text exceeding model input limit
        return "extraction_succeeded"

    @staticmethod
    def _route_after_summarization(state: WorkflowState) -> str:
        route = state.get("current_route")
        if route == "summarization_failed":
            return "summarization_failed"  # Path 10: Summarization failure
        return "summarization_succeeded"  # Path 11: Successful summarization

    def _build_graph(self):
        builder = StateGraph(WorkflowState)

        builder.add_node("crawl_website", self._crawl_website_node)
        builder.add_node("check_registry", self._check_registry_node)
        builder.add_node("select_next_pdf", self._select_next_pdf_node)
        builder.add_node("reuse_existing", self._reuse_existing_node)
        builder.add_node("validate_and_download", self._download_pdf_node)
        builder.add_node("extract_text", self._extract_text_node)
        builder.add_node("summarize_pdf", self._summarize_pdf_node)
        builder.add_node("persist_success", self._persist_success_node)
        builder.add_node("record_failure", self._record_failure_node)
        builder.add_node("finalize_workflow", self._finalize_workflow_node)

        builder.add_edge(START, "crawl_website")
        builder.add_conditional_edges(
            "crawl_website",
            self._route_after_crawl,
            {
                "no_pdfs": "finalize_workflow",
                "has_pdfs": "check_registry",
            },
        )
        builder.add_edge("check_registry", "select_next_pdf")
        builder.add_conditional_edges(
            "select_next_pdf",
            self._route_next_pdf,
            {
                "queue_empty": "finalize_workflow",
                "existing_pdf": "reuse_existing",
                "retry_extraction": "extract_text",
                "new_pdf": "validate_and_download",
            },
        )
        builder.add_edge("reuse_existing", "select_next_pdf")
        builder.add_conditional_edges(
            "validate_and_download",
            self._route_after_download,
            {
                "invalid_pdf": "record_failure",
                "download_failed": "record_failure",
                "download_succeeded": "extract_text",
            },
        )
        builder.add_conditional_edges(
            "extract_text",
            self._route_after_extraction,
            {
                "extraction_failed": "record_failure",
                "empty_or_scanned": "record_failure",
                "exceeds_input_limit": "record_failure",
                "extraction_succeeded": "summarize_pdf",
            },
        )
        builder.add_conditional_edges(
            "summarize_pdf",
            self._route_after_summarization,
            {
                "summarization_failed": "record_failure",
                "summarization_succeeded": "persist_success",
            },
        )
        builder.add_edge("persist_success", "select_next_pdf")
        builder.add_edge("record_failure", "select_next_pdf")
        builder.add_edge("finalize_workflow", END)

        return builder.compile()

    def _invoke_and_finalize(
        self,
        rid: str,
        initial_state: WorkflowState,
    ) -> dict[str, Any]:
        """Execute compiled LangGraph workflow and persist final run state in SQLite."""
        start_ts = time.perf_counter()
        try:
            final_state = self.graph.invoke(initial_state, config={"recursion_limit": 1000})
            overview = dict(final_state.get("overview", {}))
            overview["total_workflow_time_sec"] = round(time.perf_counter() - start_ts, 4)
            docs = final_state.get("final_document_results", [])
            crawled_pages = final_state.get("crawled_page_urls", [])
            errors = final_state.get("error_information", [])

            all_blocked = bool(docs) and all(
                "BLOCKED_403" in (d.get("error_message") or "")
                and d.get("processing_status") not in {"Completed", "Reused existing summary"}
                for d in docs
            )
            run_status = (
                "Blocked"
                if (final_state.get("blocked_by_protection") and not docs) or all_blocked
                else "Completed"
            )
            err_summary = (
                "; ".join(e["message"] for e in errors[:3])
                if errors and run_status == "Blocked"
                else None
            )

            self.db.complete_workflow_run(
                rid,
                status=run_status,
                overview=overview,
                documents=docs,
                crawled_pages=crawled_pages,
                error_message=err_summary,
            )
            return {
                "run_id": rid,
                "status": run_status,
                "overview": overview,
                "documents": docs,
                "crawled_pages": crawled_pages,
                "errors": errors,
            }
        except Exception as exc:
            self.db.update_stage(rid, "database_storage", "Failed", f"Unexpected workflow error: {exc}")
            self.db.complete_workflow_run(rid, status="Failed", error_message=str(exc))
            raise

    def run(
        self,
        website_url: str,
        *,
        max_depth: int | None = None,
        max_pages: int | None = None,
        dynamic_bfs: bool = True,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute the full LangGraph workflow synchronously for a website URL."""
        rid = run_id or self.db.create_workflow_run(website_url, mode="process")
        eff_depth = self.settings.default_max_depth if max_depth is None else max_depth
        eff_pages = self.settings.default_max_pages if max_pages is None else max_pages

        initial_state: WorkflowState = {
            "run_id": rid,
            "source_mode": "crawl",
            "website_url": website_url,
            "max_depth": eff_depth,
            "max_pages": eff_pages,
            "dynamic_bfs": dynamic_bfs,
        }
        return self._invoke_and_finalize(rid, initial_state)

    def run_manual_url(
        self,
        pdf_url: str,
        *,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Process a single manually provided PDF URL through validation, deduplication, extraction, and BART summarization."""
        from backend.url_utils import extract_document_name, normalize_url, validate_public_http_url

        ok, norm_url, err = validate_public_http_url(
            pdf_url,
            resolve_dns=False,
            allow_private=self.settings.allow_private_urls,
        )
        if not ok or not norm_url:
            raise ValueError(err or "Please provide a valid public http:// or https:// PDF URL.")

        rid = run_id or self.db.create_workflow_run(norm_url, mode="manual_url")
        seed = {
            "pdf_url": norm_url,
            "document_name": extract_document_name(norm_url),
            "source_page_url": "manual://pdf-url",
            "discovery_method": "manual_url",
        }
        initial_state: WorkflowState = {
            "run_id": rid,
            "source_mode": "manual_url",
            "website_url": norm_url,
            "seed_pdfs": [seed],
        }
        return self._invoke_and_finalize(rid, initial_state)

    def run_manual_upload(
        self,
        *,
        pdf_url: str,
        document_name: str,
        local_file_path: str,
        sha256_checksum: str,
        file_size_bytes: int,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Process a locally uploaded PDF through SQLite deduplication, PyMuPDF extraction, and BART summarization."""
        rid = run_id or self.db.create_workflow_run(pdf_url, mode="manual_upload")
        seed = {
            "pdf_url": pdf_url,
            "document_name": document_name,
            "source_page_url": "manual://file-upload",
            "discovery_method": "manual_upload",
            "local_file_path": local_file_path,
            "sha256_checksum": sha256_checksum,
            "file_size_bytes": file_size_bytes,
        }
        initial_state: WorkflowState = {
            "run_id": rid,
            "source_mode": "manual_upload",
            "website_url": f"Uploaded PDF: {document_name}",
            "seed_pdfs": [seed],
        }
        return self._invoke_and_finalize(rid, initial_state)
