"""End-to-end LangGraph workflow, incremental processing, and FastAPI endpoint tests."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from huggingface_hub.errors import HfHubHTTPError
from pydantic import ValidationError

from backend.database import PDFDatabase
from backend.main import (
    download_local_pdf,
    get_document_by_id,
    get_documents,
    get_evaluation,
    get_run,
    health_check,
    list_runs,
    run_evaluation_compute,
)
from backend.schemas import CrawlRequest, EvaluationRunRequest, ProcessRequest
from backend.workflow import AgenticPDFWorkflow
from tests.conftest import make_pdf_bytes


def test_langgraph_workflow_all_branches_and_incremental_reuse(temp_settings) -> None:
    db = PDFDatabase(temp_settings.database_path)
    add_third_pdf = False

    pdf1 = make_pdf_bytes(
        [
            "Technical Guidance Document 1: Pneumatic controllers account for significant methane venting. "
            "Replacing high-bleed pneumatic devices with zero-emission instrument air systems cuts emissions by 90%."
        ],
        title="Pneumatic Controllers Guidance",
    )
    pdf_empty = make_pdf_bytes([""])
    pdf_long = make_pdf_bytes([" ".join(["emission"] * 1100)], title="Very Long Technical Manual")
    pdf3 = make_pdf_bytes(
        [
            "Technical Guidance Document 3: Flare efficiency optimization requires continuous pilot monitoring "
            "and maintaining 98% destruction removal efficiency under ISO protocols."
        ],
        title="Flare Efficiency Guidance",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://ccac-mirror.test/guidance":
            links = [
                '<a href="/pdfs/pneumatic.pdf">Pneumatic Guidance</a>',
                '<a href="/pdfs/broken.pdf">Broken Link</a>',
                '<a href="/pdfs/not_a_pdf.pdf">HTML Error Link</a>',
                '<a href="/pdfs/scanned.pdf">Scanned PDF</a>',
                '<a href="/pdfs/long_manual.pdf">Long PDF</a>',
            ]
            if add_third_pdf:
                links.append('<a href="/pdfs/flare.pdf">Flare Guidance</a>')
            html = "<html><body>" + "\n".join(links) + "</body></html>"
            return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})

        if url == "https://ccac-mirror.test/pdfs/pneumatic.pdf":
            return httpx.Response(200, content=pdf1, headers={"Content-Type": "application/pdf"})
        if url == "https://ccac-mirror.test/pdfs/broken.pdf":
            return httpx.Response(404, text="Not Found")
        if url == "https://ccac-mirror.test/pdfs/not_a_pdf.pdf":
            return httpx.Response(200, text="<html>Not actually a PDF</html>", headers={"Content-Type": "text/html"})
        if url == "https://ccac-mirror.test/pdfs/scanned.pdf":
            return httpx.Response(200, content=pdf_empty, headers={"Content-Type": "application/pdf"})
        if url == "https://ccac-mirror.test/pdfs/long_manual.pdf":
            return httpx.Response(200, content=pdf_long, headers={"Content-Type": "application/pdf"})
        if url == "https://ccac-mirror.test/pdfs/flare.pdf":
            return httpx.Response(200, content=pdf3, headers={"Content-Type": "application/pdf"})
        return httpx.Response(404, text="Not Found")

    call_count = {"n": 0}

    class FakeHFClient:
        def summarization(self, text, model=None, generate_parameters=None):
            call_count["n"] += 1
            return SimpleNamespace(
                summary_text=(
                    "The document details practical methane mitigation measures for oil and gas equipment. "
                    "Implementation achieves substantial emission reductions with standard engineering controls."
                )
            )

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    workflow = AgenticPDFWorkflow(
        db=db,
        settings=temp_settings,
        http_client=client,
        hf_client=FakeHFClient(),
    )

    # First submission: processes 5 discovered links (1 succeeds, 4 fail/skip cleanly without halting)
    res1 = workflow.run("https://ccac-mirror.test/guidance")
    ov1 = res1["overview"]
    assert ov1["total_pdfs_found"] == 5
    assert ov1["new_pdfs_processed"] == 1
    assert ov1["previous_pdfs_reused"] == 0
    assert ov1["failed_pdfs"] == 4
    assert call_count["n"] == 1

    by_url_1 = {d["source_url"]: d for d in res1["documents"]}
    assert by_url_1["https://ccac-mirror.test/pdfs/pneumatic.pdf"]["processing_status"] == "Completed"
    stored_source_text = db.get_by_url("https://ccac-mirror.test/pdfs/pneumatic.pdf")["extracted_text"]
    assert "pneumatic controllers" in stored_source_text.lower()
    assert by_url_1["https://ccac-mirror.test/pdfs/broken.pdf"]["processing_status"] == "Download failed"
    assert by_url_1["https://ccac-mirror.test/pdfs/not_a_pdf.pdf"]["processing_status"] == "Invalid PDF"
    assert by_url_1["https://ccac-mirror.test/pdfs/scanned.pdf"]["processing_status"] == "Skipped - No usable extractable text"
    assert by_url_1["https://ccac-mirror.test/pdfs/long_manual.pdf"]["processing_status"] == "Skipped - Exceeds BART input limit"

    # Second submission: adds flare.pdf; pneumatic.pdf MUST be reused without re-downloading or re-summarizing
    add_third_pdf = True
    res2 = workflow.run("https://ccac-mirror.test/guidance")
    ov2 = res2["overview"]
    assert ov2["total_pdfs_found"] == 6
    assert ov2["previous_pdfs_reused"] == 1
    assert ov2["new_pdfs_processed"] == 1
    assert call_count["n"] == 2  # Only called once more for flare.pdf!

    by_url_2 = {d["source_url"]: d for d in res2["documents"]}
    assert by_url_2["https://ccac-mirror.test/pdfs/pneumatic.pdf"]["download_status"] == "Previously downloaded"
    assert by_url_2["https://ccac-mirror.test/pdfs/pneumatic.pdf"]["processing_status"] == "Reused existing summary"
    assert by_url_2["https://ccac-mirror.test/pdfs/flare.pdf"]["processing_status"] == "Completed"


def test_workflow_hf_failure_isolated_and_no_pdf_page(temp_settings) -> None:
    db = PDFDatabase(temp_settings.database_path)
    pdf_a = make_pdf_bytes(["Methane recovery system reduces compressor emissions significantly."], title="Doc A")
    pdf_b = make_pdf_bytes(["Pipeline inspection protocol ensures safe methane abatement."], title="Doc B")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://hf-fail.test/":
            return httpx.Response(
                200,
                text='<a href="/a.pdf">Doc A</a><a href="/b.pdf">Doc B</a>',
                headers={"Content-Type": "text/html"},
            )
        if url == "https://hf-fail.test/a.pdf":
            return httpx.Response(200, content=pdf_a, headers={"Content-Type": "application/pdf"})
        if url == "https://hf-fail.test/b.pdf":
            return httpx.Response(200, content=pdf_b, headers={"Content-Type": "application/pdf"})
        if url == "https://empty-site.test/":
            return httpx.Response(200, text="<html><body><p>No PDFs here</p></body></html>", headers={"Content-Type": "text/html"})
        return httpx.Response(404)

    class FlakyHFClient:
        def __init__(self) -> None:
            self.calls = 0

        def summarization(self, text, model=None, generate_parameters=None):
            self.calls += 1
            if self.calls == 1:
                resp = httpx.Response(401, request=httpx.Request("POST", "https://api-inference.huggingface.co"))
                raise HfHubHTTPError("Unauthorized", response=resp)
            return SimpleNamespace(
                summary_text="Pipeline inspection reduces methane leaks across compressor networks."
            )

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    workflow = AgenticPDFWorkflow(
        db=db,
        settings=temp_settings,
        http_client=client,
        hf_client=FlakyHFClient(),
    )

    res = workflow.run("https://hf-fail.test/")
    by_url = {d["source_url"]: d for d in res["documents"]}
    assert by_url["https://hf-fail.test/a.pdf"]["processing_status"] == "Summarization failed"
    assert by_url["https://hf-fail.test/a.pdf"]["download_status"] == "Success"
    assert by_url["https://hf-fail.test/b.pdf"]["processing_status"] == "Completed"
    assert by_url["https://hf-fail.test/b.pdf"]["summary"] is not None

    # No-PDF crawl completes cleanly without stuck Running stages
    no_pdf_res = workflow.run("https://empty-site.test/")
    assert no_pdf_res["status"] == "Completed"
    assert no_pdf_res["overview"]["total_pdfs_found"] == 0
    run_record = db.get_workflow_run(no_pdf_res["run_id"])
    assert run_record is not None
    assert all(stage["status"] != "Running" for stage in run_record["stages"])


def test_fastapi_endpoints_and_validation(temp_settings, monkeypatch) -> None:
    db = PDFDatabase(temp_settings.database_path)

    # 1. URL & SSRF schema validation
    with pytest.raises(ValidationError):
        CrawlRequest(website_url="file:///etc/passwd")
    with pytest.raises(ValidationError):
        ProcessRequest(website_url="http://127.0.0.1:8000/secret")
    with pytest.raises(ValidationError):
        ProcessRequest(website_url="http://169.254.169.254/latest/meta-data/")

    valid_req = CrawlRequest(website_url="https://www.ccacoalition.org/content/docs")
    assert valid_req.website_url.startswith("https://")

    # 2. /health
    health = health_check(settings=temp_settings, db=db)
    assert health.status == "ok"
    assert health.database_connected is True
    assert health.hf_token_configured is True

    # 3. /documents & filtering
    docs_empty = get_documents(db=db)
    assert docs_empty.total == 0

    db.upsert_discovered_pdf("https://example.org/test.pdf", "test.pdf", "https://example.org/")
    db.update_processing_result(
        "https://example.org/test.pdf",
        processing_status="Completed",
        summary="Document title: Test\n\nOverview:\nSummary.",
        extracted_text="The source describes methane emissions from compressors and monitoring practices.",
        processed_at="2026-11-25T10:00:00Z",
    )
    docs_all = get_documents(search="test.pdf", processing_status="Completed", db=db)
    assert len(docs_all.documents) == 1
    doc_id = docs_all.documents[0]["id"]
    single = get_document_by_id(doc_id=doc_id, db=db)
    assert single["document_name"] == "test.pdf"

    with pytest.raises(HTTPException) as exc_info:
        download_local_pdf(doc_id=doc_id, settings=temp_settings, db=db)
    assert exc_info.value.status_code == 404

    # 4. /runs
    runs_res = list_runs(db=db)
    assert runs_res["total"] == 0
    with pytest.raises(HTTPException) as run_exc:
        get_run(run_id="non-existent", db=db)
    assert run_exc.value.status_code == 404

    # 5. /evaluation and /evaluation/compute
    eval_snap = get_evaluation(db=db)
    assert "group_a" in eval_snap
    assert "group_b" in eval_snap

    eval_run = run_evaluation_compute(
        req=EvaluationRunRequest(
            report_name="Unit Test Eval",
            ground_truth_urls=["https://example.org/test.pdf"],
            summary_pairs=[
                {
                    "document_name": "test.pdf",
                    "generated_summary": "Document title: Test\n\nOverview:\nSummary.",
                    "reference_summary": "The source describes methane emissions from compressors and monitoring practices.",
                }
            ],
        ),
        db=db,
    )
    assert eval_run["metrics"]["group_a"]["pdf_detection_rate"]["detection_rate_pct"] == 100.0
    assert eval_run["metrics"]["group_a"]["bleu_score"]["evaluated_count"] == 1
    assert eval_run["metrics"]["group_a"]["rouge_l"]["evaluated_count"] == 1
    assert eval_run["metrics"]["group_a"]["bleu_score"]["corpus_bleu_4"] is not None
    assert eval_run["metrics"]["report_name"] == "Unit Test Eval"

    from fastapi.testclient import TestClient
    from backend.main import app, get_settings

    app.dependency_overrides[get_settings] = lambda: temp_settings
    try:
        response = TestClient(app).post(
            "/evaluation/compute",
            json={
                "report_name": "HTTP Evaluation",
                "ground_truth_urls": ["https://example.org/test.pdf"],
                "summary_pairs": [
                    {
                        "document_name": "test.pdf",
                        "generated_summary": "A generated summary.",
                        "reference_summary": "A human reference summary.",
                    }
                ],
            },
        )
        assert response.status_code == 200
        assert response.json()["metrics"]["group_a"]["bleu_score"]["evaluated_count"] == 1
        assert response.json()["metrics"]["group_b"]["processing_time"]["documents_measured"] == 0
    finally:
        app.dependency_overrides.clear()


def test_manual_pdf_url_upload_and_fastapi_testclient(temp_settings) -> None:
    from fastapi.testclient import TestClient
    from backend.main import app, get_settings
    import backend.main as main_mod

    db = PDFDatabase(temp_settings.database_path)
    pdf_bytes = make_pdf_bytes(
        [
            "OGMP 2.0 Technical Guidance on Compressor Seals: Dry gas seals reduce methane leaks by 95% "
            "compared with wet seal systems across midstream compressor stations."
        ],
        title="Compressor Seals Guidance",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://manual.test/compressor.pdf":
            return httpx.Response(200, content=pdf_bytes, headers={"Content-Type": "application/pdf"})
        return httpx.Response(404)

    class FakeHFClient:
        def __init__(self) -> None:
            self.calls = 0

        def summarization(self, text, model=None, generate_parameters=None):
            self.calls += 1
            return SimpleNamespace(
                summary_text="Dry gas seals reduce compressor methane leaks by 95% across midstream stations."
            )

    hf = FakeHFClient()
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    workflow = AgenticPDFWorkflow(db=db, settings=temp_settings, http_client=client, hf_client=hf)

    # 1. Manual PDF URL first run -> downloads & summarizes
    res_url_1 = workflow.run_manual_url("https://manual.test/compressor.pdf")
    assert res_url_1["status"] == "Completed"
    assert res_url_1["overview"]["new_pdfs_processed"] == 1
    assert hf.calls == 1
    first_seen = res_url_1["documents"][0]["first_seen_at"]

    # 2. Manual PDF URL second run -> reuses existing summary, skips download & HF call
    res_url_2 = workflow.run_manual_url("https://manual.test/compressor.pdf")
    assert res_url_2["overview"]["previous_pdfs_reused"] == 1
    assert res_url_2["overview"]["new_pdfs_processed"] == 0
    assert hf.calls == 1
    assert res_url_2["documents"][0]["first_seen_at"] == first_seen

    # 3. FastAPI TestClient checks (/health, /docs, /manual/upload, duplicate upload reuse, invalid upload)
    app.dependency_overrides[get_settings] = lambda: temp_settings
    orig_wf = main_mod.AgenticPDFWorkflow

    def _patched_wf(*args, **kwargs):
        kwargs["hf_client"] = hf
        return orig_wf(*args, **kwargs)

    main_mod.AgenticPDFWorkflow = _patched_wf
    try:
        tc = TestClient(app)
        r_health = tc.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_docs = tc.get("/docs")
        assert r_docs.status_code == 200
        assert "DocSum" in r_docs.text

        # Reject non-PDF upload
        r_bad_upload = tc.post(
            "/manual/upload",
            files={"file": ("not_pdf.pdf", b"<html>Not a PDF</html>", "application/pdf")},
        )
        assert r_bad_upload.status_code == 400

        # Valid PDF upload -> processed via PyMuPDF + BART
        r_upload_1 = tc.post(
            "/manual/upload",
            files={"file": ("compressor_upload.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_upload_1.status_code == 200
        body1 = r_upload_1.json()
        assert body1["new_pdfs_processed"] == 1
        assert body1["documents"][0]["processing_status"] == "Completed"
        assert hf.calls == 2

        # Re-uploading identical PDF -> SHA-256 deduplication reuses existing summary
        r_upload_2 = tc.post(
            "/manual/upload",
            files={"file": ("compressor_upload_copy.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_upload_2.status_code == 200
        body2 = r_upload_2.json()
        assert body2["previous_pdfs_reused"] == 1
        assert body2["new_pdfs_processed"] == 0
        assert hf.calls == 2

        # Verify GET /documents and GET /runs/{run_id} reflect real 8 stages
        r_list = tc.get("/documents")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 2  # 1 manual URL + 1 deduplicated upload

        r_run = tc.get(f"/runs/{body1['run_id']}")
        assert r_run.status_code == 200
        stage_keys = [s["key"] for s in r_run.json()["stages"]]
        assert stage_keys == [
            "website_crawling",
            "pdf_discovery",
            "pdf_validation",
            "duplicate_detection",
            "downloading",
            "text_extraction",
            "ai_summarization",
            "database_storage",
        ]
    finally:
        main_mod.AgenticPDFWorkflow = orig_wf
        app.dependency_overrides.clear()


def test_ccac_local_routes_no_index_long_pdf_and_evaluation_metrics(
    temp_settings, monkeypatch
) -> None:
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.evaluation import compute_download_success_rate
    from backend.extractor import PDFTextExtractor
    from backend.summarizer import BARTSummarizer, _split_text_into_chunks
    from scripts.serve_local_ccac_mirror import MAIN_CCAC_PATH, ensure_mirror_ready

    mirror_dir = ensure_mirror_ready()
    assert not (mirror_dir / "index.html").exists()
    main_html_file = mirror_dir / "content" / "oil-and-gas-methane-partnership-technical-guidance-documents.html"
    assert main_html_file.exists()
    main_html_text = main_html_file.read_text(encoding="utf-8")
    assert 'href="/resources/technical-guidance-document-number-1-natural-gas-driven-pneumatic-controllers-and-pumps"' in main_html_text
    assert 'href="/resources/conducting-emissions-surveys-including-emission-detection-and-quantification-equipment"' in main_html_text

    # With ALLOW_PRIVATE_URLS=true, local CCAC URL passes schema validation while metadata IPs stay blocked
    monkeypatch.setenv("ALLOW_PRIVATE_URLS", "true")
    req = CrawlRequest(website_url=f"http://127.0.0.1:8000{MAIN_CCAC_PATH}")
    assert req.website_url == f"http://127.0.0.1:8000{MAIN_CCAC_PATH}"
    with pytest.raises(ValidationError):
        ProcessRequest(website_url="http://169.254.169.254/latest/meta-data/")

    tc = TestClient(app)
    r_main = tc.get(MAIN_CCAC_PATH)
    assert r_main.status_code == 200
    assert "/resources/technical-guidance-document-number-3-centrifugal-compressors-%E2%80%9Cwet%E2%80%9D-oil-seals" in r_main.text

    # Test encoded TGD3 subpage + PDF serving
    r_sub = tc.get("/resources/technical-guidance-document-number-3-centrifugal-compressors-%E2%80%9Cwet%E2%80%9D-oil-seals")
    assert r_sub.status_code == 200
    assert "/sites/default/files/resources/2017_OGMP-TGD3-Centrifugal-Compressors_CCAC.pdf" in r_sub.text

    r_pdf = tc.get("/sites/default/files/resources/2017_OGMP-TGD8-Well-completions_CCAC.pdf")
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")

    # Long PDF mode: extraction succeeds above 1024 tokens and hierarchical chunking splits into multiple chunks
    long_text = " ".join(
        f"Technical Guidance methane emission reduction step {i} applies to compressor seals and tanks."
        for i in range(180)
    )
    chunks = _split_text_into_chunks(long_text, chunk_words=300, max_chunks=4)
    assert len(chunks) >= 2

    long_pdf_bytes = make_pdf_bytes(["\n".join([long_text[:3000], long_text[3000:6000], long_text[6000:]])])
    temp_settings.downloads_dir.mkdir(parents=True, exist_ok=True)
    long_pdf_path = temp_settings.downloads_dir / "long_test.pdf"
    long_pdf_path.write_bytes(long_pdf_bytes)
    from dataclasses import replace as dc_replace
    long_settings = dc_replace(temp_settings, summarize_long_pdfs=True)
    ext_outcome = PDFTextExtractor(long_settings).extract(long_pdf_path)
    assert ext_outcome.status == "extracted"

    class FakeChunkClient:
        def __init__(self) -> None:
            self.calls = 0

        def summarization(self, text: str, **kwargs):
            self.calls += 1
            return {"summary_text": f"Chunk summary {self.calls}: methane emissions reduction guidance."}

    fake_client = FakeChunkClient()
    sum_outcome = BARTSummarizer(long_settings, client=fake_client).summarize(
        extracted_text=ext_outcome.extracted_text or long_text,
        document_name="long_test.pdf",
    )
    assert sum_outcome.success is True
    assert fake_client.calls >= 2
    assert "Overview:" in (sum_outcome.summary or "")

    dl = compute_download_success_rate(
        [{"download_status": "Previously downloaded", "sha256_checksum": "xyz"}],
    )
    assert dl["download_success_rate_pct"] == 100.0

    # Database stats include Skipped documents in failed/excluded count
    db = PDFDatabase(temp_settings.database_path)
    db.upsert_discovered_pdf("https://example.org/over.pdf", "over.pdf", "https://example.org/")
    db.update_download_result("https://example.org/over.pdf", download_status="Success")
    db.update_processing_result(
        "https://example.org/over.pdf",
        processing_status="Skipped - Exceeds BART input limit",
    )
    assert db.get_document_stats()["failed"] == 1

    # Reset SQLite registry clears all documents, runs, and evaluations
    cleared = db.reset_registry()
    assert cleared["pdf_documents"] == 1
    assert db.get_document_stats()["total"] == 0


def test_download_summary_endpoint_and_semantic_comparison(temp_settings):
    """Verify GET /documents/{id}/summary download and all-MiniLM-L6-v2 semantic comparison."""
    from fastapi.testclient import TestClient
    from backend.comparison import compute_semantic_similarity_scores
    from backend.database import PDFDatabase
    from backend.main import app, get_settings

    db = PDFDatabase(temp_settings.database_path)
    db.upsert_discovered_pdf("https://example.org/tgd1.pdf", "tgd1.pdf", "https://example.org/")
    db.update_download_result("https://example.org/tgd1.pdf", download_status="Success")
    db.update_processing_result(
        "https://example.org/tgd1.pdf",
        processing_status="Completed",
        extracted_text="Pneumatic controllers emit methane during continuous bleed operation.",
        summary=(
            "Title: TGD1 Pneumatic Controllers\n"
            "Overview: Natural gas-driven pneumatic controllers vent methane during operation; "
            "converting to instrument air or zero-bleed devices eliminates emissions.\n"
            "Key Points:\n- Replace continuous-bleed devices.\n"
            "Conclusion / Takeaways: Zero-bleed retrofits achieve high methane abatement."
        ),
        page_count=12,
    )
    docs = db.list_documents()
    doc_id = docs[0]["id"]

    app.dependency_overrides[get_settings] = lambda: temp_settings
    try:
        tc = TestClient(app)
        resp = tc.get(f"/documents/{doc_id}/summary")
        assert resp.status_code == 200
        assert "attachment;" in resp.headers.get("content-disposition", "")
        assert "tgd1_summary.txt" in resp.headers.get("content-disposition", "")
        assert "Overview:" in resp.text

        not_found = tc.get("/documents/999999/summary")
        assert not_found.status_code == 404
    finally:
        app.dependency_overrides.clear()

    sem = compute_semantic_similarity_scores(
        [
            {
                "document_name": "tgd1.pdf",
                "generated_summary": "Pneumatic controllers vent methane and can be replaced with zero-bleed air systems.",
                "reference_summary": "Replacing continuous-bleed natural gas pneumatic controllers with instrument air eliminates methane venting.",
            }
        ]
    )
    assert sem["evaluated_count"] == 1
    assert sem["average_semantic_similarity"] is not None
    assert sem["average_semantic_similarity"] > 50.0


def test_dynamic_bfs_priority_and_adaptive_depth(temp_settings):
    """Verify dynamic BFS prioritizes technical/resource links and expands depth by 1 when 0 PDFs at depth 0."""
    from backend.crawler import BFSCrawler

    visited_order: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        visited_order.append(url)
        if url == "https://example.org/":
            html = (
                '<html><body>'
                '<a href="/about">About</a>'
                '<a href="/resources/technical-guidance">Technical Guidance</a>'
                '</body></html>'
            )
            return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})
        if url == "https://example.org/resources/technical-guidance":
            html = '<html><body><a href="/files/guide.pdf">Guide PDF</a></body></html>'
            return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})
        if url == "https://example.org/about":
            return httpx.Response(200, text="<html><body>About us</body></html>", headers={"Content-Type": "text/html"})
        if url == "https://example.org/files/guide.pdf":
            return httpx.Response(200, content=b"%PDF-1.4\n%test\n%%EOF", headers={"Content-Type": "application/pdf"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        crawler = BFSCrawler(settings=temp_settings, client=client)
        # With max_depth=0 and dynamic_bfs=True, 0 PDFs on root triggers adaptive +1 hop & visits technical-guidance before about
        result = crawler.crawl("https://example.org/", max_depth=0, max_pages=5, dynamic_bfs=True)

    assert len(result.discovered_pdfs) == 1
    assert result.discovered_pdfs[0].pdf_url == "https://example.org/files/guide.pdf"
    # Priority link must be visited before low-priority /about
    idx_tech = visited_order.index("https://example.org/resources/technical-guidance")
    idx_about = visited_order.index("https://example.org/about")
    assert idx_tech < idx_about


def test_workflow_specific_evaluation_scopes_to_current_run(temp_settings):
    """Verify Evaluation dynamically evaluates only the PDFs found in the current workflow run."""
    from fastapi.testclient import TestClient
    from backend.database import PDFDatabase
    from backend.main import app, get_settings

    db = PDFDatabase(temp_settings.database_path)

    # Seed 2 PDFs from Run 1 and 1 PDF from Run 2 in SQLite
    for idx, name in enumerate(["doc1.pdf", "doc2.pdf", "doc3.pdf"], start=1):
        url = f"https://example.org/{name}"
        db.upsert_discovered_pdf(url, name, "https://example.org/")
        db.update_download_result(url, download_status="Success", sha256_checksum=f"sha{idx}")
        db.update_processing_result(
            url,
            processing_status="Completed",
            extracted_text=(
                f"Natural gas facilities use technical guidance for {name} to quantify and mitigate methane emissions across operations."
            ),
            summary=f"Document title: {name}\n\nOverview:\nMethane guidance summary for {name}.",
            page_count=5,
        )

    run1_id = db.create_workflow_run("https://example.org/site-a", mode="process")
    db.complete_workflow_run(
        run1_id,
        status="Completed",
        overview={"new_pdfs_downloaded": 2, "previous_pdfs_reused": 0},
        documents=[
            {"pdf_url": "https://example.org/doc1.pdf", "document_name": "doc1.pdf"},
            {"pdf_url": "https://example.org/doc2.pdf", "document_name": "doc2.pdf"},
        ],
        crawled_pages=["https://example.org/site-a"],
    )

    run2_id = db.create_workflow_run("https://example.org/site-b", mode="process")
    db.complete_workflow_run(
        run2_id,
        status="Completed",
        overview={"new_pdfs_downloaded": 1, "previous_pdfs_reused": 0},
        documents=[
            {"pdf_url": "https://example.org/doc3.pdf", "document_name": "doc3.pdf"},
        ],
        crawled_pages=["https://example.org/site-b"],
    )

    app.dependency_overrides[get_settings] = lambda: temp_settings
    try:
        tc = TestClient(app)
        # Default GET /evaluation evaluates ONLY Run 2 (site-b -> doc3.pdf)
        ev_latest = tc.get("/evaluation").json()
        assert ev_latest["target_url"] == "https://example.org/site-b"
        assert [d["document_name"] for d in ev_latest["available_documents"]] == ["doc3.pdf"]
        assert ev_latest["group_a"]["bleu_score"]["evaluated_count"] == 1

        # Passing run_id=run1_id evaluates ONLY Run 1 (site-a -> doc1.pdf, doc2.pdf)
        ev_run1 = tc.get(f"/evaluation?run_id={run1_id}").json()
        assert ev_run1["target_url"] == "https://example.org/site-a"
        assert [d["document_name"] for d in ev_run1["available_documents"]] == ["doc1.pdf", "doc2.pdf"]
        assert ev_run1["group_a"]["bleu_score"]["evaluated_count"] == 2
    finally:
        app.dependency_overrides.clear()
