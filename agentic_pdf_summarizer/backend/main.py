"""FastAPI application for DocSum endpoints, workflow tracking, and evaluation."""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Any

from anyio import to_thread
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config import Settings, get_settings
from backend.crawler import BFSCrawler
from backend.database import PDFDatabase
from backend.evaluation import build_live_evaluation_snapshot
from backend.schemas import (
    AsyncProcessStartResponse,
    CrawlErrorItem,
    CrawlRequest,
    CrawlResponse,
    DiscoveredPDFItem,
    DocumentsListResponse,
    EvaluationRunRequest,
    AutoEvaluationRequest,
    HealthResponse,
    ManualPDFUrlRequest,
    ProcessRequest,
    ProcessResponse,
    ProcessingOverview,
)
from backend.workflow import AgenticPDFWorkflow

logger = logging.getLogger(__name__)

_startup_settings = get_settings()

app = FastAPI(
    title="DocSum",
    description=(
        "DocSum — Agentic Framework to Download PDFs and Summarize. "
        "LangGraph-orchestrated BFS web crawler, SQLite duplicate-prevention registry, "
        "PyMuPDF text extractor, and Hugging Face BART summarizer."
    ),
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_startup_settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Central error handler that avoids leaking stack traces, server paths, or secrets."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred while processing the request."},
    )


def get_db(settings: Settings = Depends(get_settings)) -> PDFDatabase:
    return PDFDatabase(settings.database_path)


def _execute_workflow_task(
    run_id: str,
    req: ProcessRequest,
    settings: Settings,
) -> dict[str, Any]:
    db = PDFDatabase(settings.database_path)
    workflow = AgenticPDFWorkflow(
        db=db,
        settings=settings,
        hf_token_override=req.hf_token,
    )
    return workflow.run(
        req.website_url,
        max_depth=req.max_depth,
        max_pages=req.max_pages,
        dynamic_bfs=req.dynamic_bfs,
        run_id=run_id,
    )


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check(
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> HealthResponse:
    """Check API availability, SQLite connectivity, and Hugging Face configuration."""
    stats = db.get_document_stats()
    return HealthResponse(
        status="ok",
        database_connected=True,
        hf_token_configured=bool(settings.hf_token),
        bart_model=settings.hf_bart_model,
        total_documents_in_registry=stats["total"],
    )


@app.post("/crawl", response_model=CrawlResponse, tags=["Crawling"])
async def crawl_website(
    req: CrawlRequest,
    settings: Settings = Depends(get_settings),
) -> CrawlResponse:
    """Crawl a website using BFS and discover candidate PDF links without downloading them."""
    crawler = BFSCrawler(settings=settings)
    try:
        result = await to_thread.run_sync(
            lambda: crawler.crawl(
                req.website_url,
                max_depth=req.max_depth,
                max_pages=req.max_pages,
                dynamic_bfs=req.dynamic_bfs,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return CrawlResponse(
        website_url=result.website_url,
        normalized_start_url=result.normalized_start_url,
        pages_crawled=len(result.crawled_pages),
        crawled_pages=result.crawled_pages,
        blocked_pages=result.blocked_pages,
        total_pdfs_found=len(result.discovered_pdfs),
        discovered_pdfs=[
            DiscoveredPDFItem(
                pdf_url=d.pdf_url,
                document_name=d.document_name,
                source_page_url=d.source_page_url,
                discovery_method=d.discovery_method,
                content_type=d.content_type,
                http_status=d.http_status,
            )
            for d in result.discovered_pdfs
        ],
        candidate_links_checked=result.candidate_links_checked,
        blocked_by_protection=result.blocked_by_protection,
        crawl_time_sec=result.crawl_time_sec,
        errors=[
            CrawlErrorItem(
                url=e.url,
                error_type=e.error_type,
                message=e.message,
                status_code=e.status_code,
            )
            for e in result.errors
        ],
    )


def _to_process_response(output: dict[str, Any]) -> ProcessResponse:
    """Convert raw workflow output dict into a typed ProcessResponse."""
    overview = ProcessingOverview(**output["overview"])
    return ProcessResponse(
        run_id=output["run_id"],
        status=output["status"],
        website_url=overview.website_url,
        total_pdfs_found=overview.total_pdfs_found,
        valid_pdfs=overview.valid_pdfs,
        new_pdfs_processed=overview.new_pdfs_processed,
        previous_pdfs_reused=overview.previous_pdfs_reused,
        failed_pdfs=overview.failed_pdfs,
        overview=overview,
        documents=output["documents"],
        crawled_pages=output["crawled_pages"],
        errors=output["errors"],
    )


@app.post("/process", response_model=ProcessResponse, tags=["Workflow"])
async def process_website(
    req: ProcessRequest,
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> ProcessResponse:
    """Execute the complete LangGraph workflow synchronously and return final results."""
    run_id = db.create_workflow_run(req.website_url, mode="process")
    try:
        output = await to_thread.run_sync(
            lambda: _execute_workflow_task(run_id, req, settings)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _to_process_response(output)


@app.post("/process/async", response_model=AsyncProcessStartResponse, tags=["Workflow"])
async def start_process_async(
    req: ProcessRequest,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> AsyncProcessStartResponse:
    """Start the LangGraph workflow in the background and return a run_id for live stage polling."""
    run_id = db.create_workflow_run(req.website_url, mode="process_async")
    background_tasks.add_task(_execute_workflow_task, run_id, req, settings)
    return AsyncProcessStartResponse(
        run_id=run_id,
        status="Running",
        website_url=req.website_url,
        message="LangGraph workflow started. Poll GET /runs/{run_id} for live stage updates.",
    )


@app.post("/manual/pdf-url", response_model=ProcessResponse, tags=["Manual Input"])
async def process_manual_pdf_url(
    req: ManualPDFUrlRequest,
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> ProcessResponse:
    """Fallback: validate, deduplicate, download, extract, and summarize a single manual PDF URL."""
    workflow = AgenticPDFWorkflow(
        db=db,
        settings=settings,
        hf_token_override=req.hf_token,
    )
    try:
        output = await to_thread.run_sync(lambda: workflow.run_manual_url(req.pdf_url))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_process_response(output)


@app.post("/manual/upload", response_model=ProcessResponse, tags=["Manual Input"])
async def process_manual_pdf_upload(
    file: UploadFile = File(...),
    hf_token: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> ProcessResponse:
    """Fallback: upload a local PDF file and process it through validation, SQLite deduplication, extraction, and BART summarization."""
    raw_name = Path(file.filename or "uploaded_document.pdf").name
    safe_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", raw_name).strip(" .") or "uploaded_document.pdf"
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty (0 bytes).")
    if len(raw_bytes) > settings.max_pdf_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"Uploaded file exceeds maximum allowed size ({len(raw_bytes)} > {settings.max_pdf_bytes} bytes).",
        )
    if b"%PDF-" not in raw_bytes[:1024]:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file failed PDF signature check (missing %PDF- header).",
        )

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    synthetic_url = f"upload://sha256/{sha256}"
    downloads_root = settings.downloads_dir.resolve()
    downloads_root.mkdir(parents=True, exist_ok=True)
    stem = safe_name[:-4] if safe_name.lower().endswith(".pdf") else safe_name
    local_filename = f"{stem[:80]}_{sha256[:8]}.pdf"
    target_path = (downloads_root / local_filename).resolve()
    if not target_path.is_relative_to(downloads_root):
        raise HTTPException(status_code=400, detail="Invalid upload filename.")
    target_path.write_bytes(raw_bytes)

    workflow = AgenticPDFWorkflow(
        db=db,
        settings=settings,
        hf_token_override=hf_token,
    )
    output = await to_thread.run_sync(
        lambda: workflow.run_manual_upload(
            pdf_url=synthetic_url,
            document_name=safe_name,
            local_file_path=str(target_path),
            sha256_checksum=sha256,
            file_size_bytes=len(raw_bytes),
        )
    )
    return _to_process_response(output)


@app.get("/runs", tags=["Workflow"])
def list_runs(
    limit: int = 20,
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """List recent LangGraph workflow executions."""
    runs = db.list_workflow_runs(limit=limit)
    return {"total": len(runs), "runs": runs}


@app.get("/runs/{run_id}", tags=["Workflow"])
def get_run(
    run_id: str,
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """Return real-time stage progress, event log, and results for a workflow run."""
    run = db.get_workflow_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Workflow run '{run_id}' not found.")
    return run


@app.get("/documents", response_model=DocumentsListResponse, tags=["Documents"])
def get_documents(
    limit: int = 200,
    offset: int = 0,
    processing_status: str | None = None,
    download_status: str | None = None,
    search: str | None = None,
    db: PDFDatabase = Depends(get_db),
) -> DocumentsListResponse:
    """Return all saved PDF records, download statuses, processing statuses, and summaries."""
    docs = db.list_documents(
        limit=limit,
        offset=offset,
        processing_status=processing_status,
        download_status=download_status,
        search=search,
    )
    stats = db.get_document_stats()
    return DocumentsListResponse(
        total=stats["total"],
        stats=stats,
        documents=docs,
    )


@app.get("/documents/{doc_id}", tags=["Documents"])
def get_document_by_id(
    doc_id: int,
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """Return full metadata and summary for a single SQLite PDF document record."""
    doc = db.get_by_id(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Document ID {doc_id} not found.")
    doc.pop("extracted_text", None)
    return doc


@app.get("/documents/{doc_id}/file", tags=["Documents"])
def download_local_pdf(
    doc_id: int,
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> FileResponse:
    """Serve the locally downloaded PDF file if available inside the downloads directory."""
    doc = db.get_by_id(doc_id)
    if not doc or not doc.get("local_file_path"):
        raise HTTPException(status_code=404, detail="Local PDF file not found for this record.")
    downloads_root = settings.downloads_dir.resolve()
    path = Path(doc["local_file_path"]).resolve()
    if not path.is_relative_to(downloads_root) or not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Local PDF file unavailable.")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=doc["document_name"],
        content_disposition_type="inline",
    )


@app.get("/documents/{doc_id}/summary", tags=["Documents"])
def download_document_summary(
    doc_id: int,
    db: PDFDatabase = Depends(get_db),
) -> Response:
    """Download the structured BART summary for a stored PDF document as a .txt file."""
    from fastapi.responses import Response
    from backend.summary_exporter import build_downloadable_summary_text

    doc = db.get_by_id(doc_id)
    if not doc or not doc.get("summary"):
        raise HTTPException(status_code=404, detail="Summary not available for this document.")
    filename, content = build_downloadable_summary_text(doc)
    return Response(
        content=content,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/registry/reset", tags=["Documents"])
def reset_sqlite_registry(
    settings: Settings = Depends(get_settings),
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """Reset the SQLite registry, workflow logs, evaluation reports, and downloaded PDFs."""
    cleared = db.reset_registry()
    deleted_files = 0
    if settings.downloads_dir.exists():
        for pdf_file in settings.downloads_dir.glob("*.pdf"):
            try:
                pdf_file.unlink()
                deleted_files += 1
            except OSError:
                pass
    return {
        "status": "ok",
        "message": "SQLite registry and downloaded PDFs cleared.",
        "cleared": cleared,
        "deleted_files": deleted_files,
    }


@app.get("/evaluation", tags=["Evaluation"])
def get_evaluation(
    run_id: str | None = None,
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """Return workflow-specific live operational, BLEU, ROUGE-L, and timing metrics."""
    return build_live_evaluation_snapshot(db, run_id=run_id)


@app.post("/evaluation/auto", tags=["Evaluation"])
def run_auto_evaluation(
    req: AutoEvaluationRequest | None = None,
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """Compute and persist workflow-specific automatic evaluation metrics."""
    run_id = req.run_id if req else None
    selected = req.selected_document_names if req else None
    overrides = req.reference_overrides if req else None
    snapshot = build_live_evaluation_snapshot(
        db,
        selected_document_names=selected,
        reference_overrides=overrides,
        run_id=run_id,
    )
    snapshot["report_name"] = "Evaluation Report"
    return db.save_evaluation_report("Evaluation Report", snapshot["target_url"], snapshot)


@app.post("/evaluation/compute", tags=["Evaluation"])
def run_evaluation_compute(
    req: EvaluationRunRequest,
    db: PDFDatabase = Depends(get_db),
) -> dict[str, Any]:
    """Compute operational and reference-based metrics and save the report."""
    snapshot = build_live_evaluation_snapshot(
        db,
        ground_truth_urls=req.ground_truth_urls,
        summary_pairs=[pair.model_dump() for pair in req.summary_pairs],
        target_url=req.target_url,
    )
    snapshot["report_name"] = req.report_name
    return db.save_evaluation_report(req.report_name, snapshot["target_url"], snapshot)


# Mount built-in CCAC OGMP Technical Guidance local site at exact /content/..., /resources/..., /sites/... paths
try:
    from scripts.serve_local_ccac_mirror import (
        MAIN_CCAC_HTML_FILE,
        MAIN_CCAC_PATH,
        PART1_CCAC_HTML_FILE,
        PART1_CCAC_PATH,
        PART2_CCAC_HTML_FILE,
        PART2_CCAC_PATH,
        RESOURCES_HTML_DIR,
        RESOURCES_PDF_DIR,
        ensure_mirror_ready,
        resolve_resource_item,
    )

    ensure_mirror_ready()

    @app.api_route(MAIN_CCAC_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route(f"{MAIN_CCAC_PATH}.html", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_ccac_main_page() -> FileResponse:
        if not MAIN_CCAC_HTML_FILE.exists():
            raise HTTPException(status_code=404, detail="CCAC main page not found")
        return FileResponse(MAIN_CCAC_HTML_FILE, media_type="text/html")

    @app.api_route(PART1_CCAC_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route(f"{PART1_CCAC_PATH}.html", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_ccac_part1_page() -> FileResponse:
        if not PART1_CCAC_HTML_FILE.exists():
            raise HTTPException(status_code=404, detail="CCAC part 1 page not found")
        return FileResponse(PART1_CCAC_HTML_FILE, media_type="text/html")

    @app.api_route(PART2_CCAC_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route(f"{PART2_CCAC_PATH}.html", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_ccac_part2_page() -> FileResponse:
        if not PART2_CCAC_HTML_FILE.exists():
            raise HTTPException(status_code=404, detail="CCAC part 2 page not found")
        return FileResponse(PART2_CCAC_HTML_FILE, media_type="text/html")

    @app.api_route("/resources/{slug:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_ccac_resource_page(slug: str) -> FileResponse:
        clean_slug = slug.removesuffix(".html")
        item = resolve_resource_item(clean_slug)
        if item is None:
            raise HTTPException(status_code=404, detail="CCAC resource subpage not found")
        html_file = (RESOURCES_HTML_DIR / f"{item.slug}.html").resolve()
        if not html_file.is_relative_to(RESOURCES_HTML_DIR.resolve()) or not html_file.exists():
            raise HTTPException(status_code=404, detail="CCAC resource HTML missing")
        return FileResponse(html_file, media_type="text/html")

    @app.api_route("/sites/default/files/resources/{filename}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_ccac_resource_pdf(filename: str) -> FileResponse:
        safe_name = Path(filename).name
        pdf_file = (RESOURCES_PDF_DIR / safe_name).resolve()
        if not pdf_file.is_relative_to(RESOURCES_PDF_DIR.resolve()) or not pdf_file.exists():
            raise HTTPException(status_code=404, detail="CCAC PDF not found")
        return FileResponse(pdf_file, media_type="application/pdf")
except Exception as exc:
    logger.warning("Could not mount built-in CCAC local pages: %s", exc)

# Serve built frontend SPA if frontend/dist exists
_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.exists() and (_FRONTEND_DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> FileResponse:
        candidate = (_FRONTEND_DIST / full_path).resolve()
        dist_root = _FRONTEND_DIST.resolve()
        if full_path and candidate.is_relative_to(dist_root) and candidate.exists() and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def api_root() -> dict[str, Any]:
        return {
            "service": "DocSum",
            "status": "running",
            "swagger_ui": "/docs",
            "health": "/health",
            "frontend_note": "Run 'cd frontend && npm install && npm run dev' (or 'npm run build') to serve the React UI.",
        }
