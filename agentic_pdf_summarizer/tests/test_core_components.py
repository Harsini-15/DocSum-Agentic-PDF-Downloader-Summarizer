"""Unit tests for URL normalization, SQLite registry, BFS crawler, downloader, extractor, summarizer, and evaluation."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from backend.crawler import BFSCrawler, extract_links_from_html
from backend.database import PDFDatabase
from backend.downloader import PDFDownloader
from backend.evaluation import (
    build_live_evaluation_snapshot,
    compute_bleu_scores,
    compute_download_success_rate,
    compute_pdf_detection_rate,
    compute_processing_time_metrics,
    compute_rouge_l_scores,
)
from backend.extractor import PDFTextExtractor
from backend.summarizer import BARTSummarizer
from backend.url_utils import is_same_domain, normalize_url, validate_public_http_url
from tests.conftest import make_pdf_bytes


def test_url_normalization_and_same_domain() -> None:
    u1 = normalize_url("/docs/guide.pdf#page=3?utm_source=x", "https://Example.COM/content/")
    assert u1 == "https://example.com/docs/guide.pdf"

    u2 = normalize_url("https://example.com:443/page/?b=2&a=1&utm_medium=email#top")
    assert u2 == "https://example.com/page?a=1&b=2"

    assert normalize_url("mailto:info@example.com") is None
    assert normalize_url("javascript:void(0)") is None
    assert normalize_url("#section") is None

    assert is_same_domain("https://www.ccacoalition.org/a", "https://ccacoalition.org/b")
    assert not is_same_domain("https://otherdomain.org/a", "https://ccacoalition.org/b")

    # SSRF validation checks
    assert validate_public_http_url("file:///etc/passwd")[0] is False
    assert validate_public_http_url("http://localhost:8000/admin")[0] is False
    assert validate_public_http_url("http://127.0.0.1/test")[0] is False
    assert validate_public_http_url("http://169.254.169.254/latest/meta-data/")[0] is False
    assert validate_public_http_url("http://10.0.0.5/internal")[0] is False
    assert validate_public_http_url("https://www.ccacoalition.org/content/docs")[0] is True


def test_sqlite_unique_url_and_timestamps(tmp_path) -> None:
    db = PDFDatabase(tmp_path / "registry.db")
    rec1 = db.upsert_discovered_pdf(
        "https://example.org/doc1.pdf", "doc1.pdf", "https://example.org/"
    )
    assert rec1["first_seen_at"] == rec1["last_seen_at"]
    assert rec1["first_seen_at"].endswith("Z")

    rec2 = db.upsert_discovered_pdf(
        "https://example.org/doc1.pdf", "doc1.pdf", "https://example.org/sub"
    )
    assert rec2["id"] == rec1["id"]
    assert rec2["first_seen_at"] == rec1["first_seen_at"]

    # Raw UNIQUE constraint check at SQLite level
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        with db._connect() as conn:
            conn.execute(
                """
                INSERT INTO pdf_documents (
                    pdf_url, document_name, source_page_url,
                    first_seen_at, last_seen_at, download_status, processing_status
                ) VALUES (?, ?, ?, ?, ?, 'Pending', 'Pending')
                """,
                ("https://example.org/doc1.pdf", "dup.pdf", "https://example.org/", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )


def test_existing_database_migrates_extracted_text_column(tmp_path) -> None:
    import sqlite3

    database_path = tmp_path / "legacy.db"
    with sqlite3.connect(database_path) as conn:
        conn.execute(
            """
            CREATE TABLE pdf_documents (
                id INTEGER PRIMARY KEY,
                pdf_url TEXT,
                download_status TEXT,
                processing_status TEXT,
                sha256_checksum TEXT
            )
            """
        )

    db = PDFDatabase(database_path)
    with db._connect() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(pdf_documents)")}
    assert "extracted_text" in columns


def test_bfs_crawler_discovers_pdf_and_non_pdf_extension_and_blocks(temp_settings) -> None:
    valid_pdf = make_pdf_bytes(["Methane leak detection and repair guidance for oil and gas."])

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://docs.test/":
            html = """
            <html><body>
              <a href="/subpage#frag">Subpage</a>
              <a href="https://external.org/out.pdf">External PDF</a>
              <a href="/files/report1.pdf">Report 1</a>
              <a href="/download?id=42">Download Guidance PDF</a>
            </body></html>
            """
            return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})
        if url == "https://docs.test/subpage":
            html = """
            <html><body>
              <a href="/files/report1.pdf">Duplicate Report 1</a>
              <a href="/files/report2.pdf">Report 2</a>
            </body></html>
            """
            return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})
        if url == "https://docs.test/download?id=42":
            return httpx.Response(
                302,
                headers={"Location": "https://docs.test/assets/redirected_guidance.bin"},
            )
        if url == "https://docs.test/assets/redirected_guidance.bin":
            return httpx.Response(
                200,
                content=valid_pdf if request.method == "GET" else b"",
                headers={
                    "Content-Type": "application/pdf",
                    "Content-Disposition": 'attachment; filename="guidance_42.pdf"',
                },
            )
        if url in {"https://docs.test/files/report1.pdf", "https://docs.test/files/report2.pdf"}:
            return httpx.Response(
                200,
                content=valid_pdf if request.method == "GET" else b"",
                headers={"Content-Type": "application/pdf"},
            )
        return httpx.Response(404, text="Not Found")

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    crawler = BFSCrawler(settings=temp_settings, client=client)
    res = crawler.crawl("https://docs.test/", max_depth=1, max_pages=10)

    discovered_urls = {d.pdf_url for d in res.discovered_pdfs}
    assert "https://docs.test/files/report1.pdf" in discovered_urls
    assert "https://docs.test/files/report2.pdf" in discovered_urls
    assert "https://docs.test/assets/redirected_guidance.bin" in discovered_urls
    assert "https://external.org/out.pdf" not in discovered_urls
    assert len(res.crawled_pages) == 2


def test_crawler_reports_cloudflare_challenge_without_fabricating(temp_settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            text="<!DOCTYPE html><html><head><title>Just a moment...</title></head></html>",
            headers={"Content-Type": "text/html", "cf-mitigated": "challenge", "server": "cloudflare"},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    crawler = BFSCrawler(settings=temp_settings, client=client)
    res = crawler.crawl("https://blocked.test/docs")

    assert res.blocked_by_protection is True
    assert res.discovered_pdfs == []
    assert any("cloudflare" in e.message.lower() for e in res.errors)


def test_downloader_rejects_html_and_saves_valid_pdf(temp_settings) -> None:
    valid_pdf = make_pdf_bytes(["Valid PDF content for methane reduction."])

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("fake.pdf"):
            return httpx.Response(200, text="<html><body>Error Page</body></html>", headers={"Content-Type": "text/html"})
        return httpx.Response(200, content=valid_pdf, headers={"Content-Type": "application/pdf"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    downloader = PDFDownloader(settings=temp_settings, client=client)

    bad = downloader.validate_and_download("https://docs.test/fake.pdf")
    assert bad.is_valid_pdf is False
    assert bad.download_status == "Invalid PDF"

    good = downloader.validate_and_download("https://docs.test/real.pdf")
    assert good.is_valid_pdf is True
    assert good.download_status == "Success"
    assert good.sha256_checksum is not None
    assert good.local_file_path is not None


def test_extractor_handles_valid_scanned_and_over_limit(temp_settings, tmp_path) -> None:
    extractor = PDFTextExtractor(settings=temp_settings)

    # 1. Valid PDF
    valid_path = tmp_path / "valid.pdf"
    valid_path.write_bytes(
        make_pdf_bytes(
            ["OGMP technical guidance recommends 45% methane reduction using LDAR surveys at compressor stations."],
            title="OGMP LDAR Guidance",
        )
    )
    ok = extractor.extract(valid_path)
    assert ok.status == "extracted"
    assert ok.title == "OGMP LDAR Guidance"

    # 2. Empty / Scanned PDF
    empty_path = tmp_path / "empty.pdf"
    empty_path.write_bytes(make_pdf_bytes([""]))
    empty = extractor.extract(empty_path)
    assert empty.status == "empty_or_scanned"

    # 3. Exceeds BART 1024-token limit
    long_text = " ".join(["methane"] * 1100)
    long_path = tmp_path / "long.pdf"
    long_path.write_bytes(make_pdf_bytes([long_text]))
    too_long = extractor.extract(long_path)
    assert too_long.status == "exceeds_input_limit"
    assert "exceeds BART's 1024-token input limit" in (too_long.error_message or "")


def test_summarizer_structured_output_and_missing_token(temp_settings) -> None:
    no_token_settings = temp_settings.__class__(**{**temp_settings.__dict__, "hf_token": ""})
    missing = BARTSummarizer(settings=no_token_settings).summarize(
        extracted_text="Methane emissions guidance text.",
        document_name="doc.pdf",
    )
    assert missing.success is False
    assert "HF_TOKEN" in (missing.error_message or "")

    class FakeHFClient:
        def summarization(self, text, model=None, generate_parameters=None):
            return SimpleNamespace(
                summary_text=(
                    "This guidance outlines methane leak detection and repair protocols for oil and gas facilities. "
                    "Operators should deploy optical gas imaging cameras quarterly to cut fugitive emissions by 45%. "
                    "Consistent monitoring ensures accurate OGMP Level 4 reporting."
                )
            )

    summarizer = BARTSummarizer(settings=temp_settings, client=FakeHFClient())
    res = summarizer.summarize(
        extracted_text=(
            "OGMP 2.0 Technical Guidance on Leak Detection and Repair (LDAR). "
            "Operators should inspect valves, flanges, and compressors quarterly using optical gas imaging. "
            "Field programs demonstrate up to 45% reduction in fugitive methane emissions across upstream facilities. "
            "Recommended methodology aligns with OGMP Level 4 source-level quantification."
        ),
        document_name="ldar_guidance.pdf",
        metadata_title="OGMP LDAR Technical Guidance",
    )
    assert res.success is True
    assert res.summary is not None
    for section in (
        "Document title:",
        "Overview:",
        "Key points:",
        "Important technical details:",
        "Conclusion:",
    ):
        assert section in res.summary


def test_evaluation_metrics_calculations() -> None:
    det = compute_pdf_detection_rate(
        ["https://a.org/1.pdf", "https://a.org/2.pdf#page=1"],
        ["https://a.org/1.pdf", "https://a.org/2.pdf", "https://a.org/3.pdf"],
    )
    assert det["total_known_pdf_links"] == 3
    assert det["correctly_detected_pdf_links"] == 2
    assert det["detection_rate_pct"] == 66.67

    dl_zero = compute_download_success_rate([])
    assert dl_zero["download_success_rate_pct"] is None

    dl = compute_download_success_rate(
        [
            {"download_status": "Success", "sha256_checksum": "abc"},
            {"download_status": "Failed"},
            {"download_status": "Invalid PDF"},
        ]
    )
    assert dl["total_detected_valid_pdfs"] == 2
    assert dl["successfully_downloaded_pdfs"] == 1
    assert dl["download_success_rate_pct"] == 50.0

def test_reference_based_bleu_rouge_scores_and_missing_references() -> None:
    pairs = [
        {
            "document_name": "same.pdf",
            "generated_summary": "Operators inspect valves every quarter.",
            "reference_summary": "Operators inspect valves every quarter.",
        }
    ]
    bleu = compute_bleu_scores(pairs)
    rouge = compute_rouge_l_scores(pairs)
    assert bleu["evaluated_count"] == 1
    assert bleu["average_bleu_1"] == 100.0
    assert bleu["average_bleu_4"] == 100.0
    assert bleu["corpus_bleu_4"] == 100.0
    assert rouge["average_rouge_l_f1"] == 100.0
    assert rouge["average_rouge_l_precision"] == 100.0
    assert rouge["average_rouge_l_recall"] == 100.0
    assert compute_bleu_scores([])["average_bleu_4"] is None
    assert compute_rouge_l_scores([])["average_rouge_l_f1"] is None


def test_evaluation_snapshot_contains_operations_references_and_time(temp_settings) -> None:
    db = PDFDatabase(temp_settings.database_path)
    snapshot = build_live_evaluation_snapshot(
        db,
        ground_truth_urls=[],
        summary_pairs=[
            {
                "document_name": "same.pdf",
                "generated_summary": "Operators inspect valves every quarter.",
                "reference_summary": "Operators inspect valves every quarter.",
            }
        ],
    )
    values = {row["metric"]: row["value"] for row in snapshot["evaluation_summary_table"]}
    assert values["PDF Detection Rate"] == "Not evaluated yet"
    assert values["Download Success Rate"] == "Not evaluated yet"
    assert values["Avg BLEU-1 / BLEU-4"] == "100.00 / 100.00"
    assert snapshot["group_a"]["rouge_l"]["evaluated_count"] == 1
    assert snapshot["group_b"]["processing_time"]["documents_measured"] == 0


def test_processing_time_metrics_include_per_page_and_run_averages() -> None:
    metrics = compute_processing_time_metrics(
        [
            {
                "download_time_sec": 1.0,
                "extraction_time_sec": 2.0,
                "summarization_time_sec": 3.0,
                "total_time_sec": 6.0,
                "page_count": 2,
            }
        ],
        [
            {"overview": {"total_workflow_time_sec": 10, "new_pdfs_processed": 1}},
            {
                "overview": {
                    "total_workflow_time_sec": 2,
                    "previous_pdfs_reused": 1,
                    "new_pdfs_processed": 0,
                }
            },
        ],
    )
    assert metrics["avg_processing_time_per_page_sec"] == 3.0
    assert metrics["avg_fresh_workflow_time_sec"] == 10.0
    assert metrics["avg_reused_workflow_time_sec"] == 2.0


def test_bfs_respects_max_depth_no_revisit_and_retries(temp_settings) -> None:
    valid_pdf = make_pdf_bytes(["Depth 1 guidance document."])
    visit_counts: dict[str, int] = {}
    attempts = {"retry_pdf": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        visit_counts[url] = visit_counts.get(url, 0) + 1
        if url == "https://depth.test/":
            return httpx.Response(
                200,
                text='<a href="/level1">L1</a><a href="/level1">L1 Again</a>',
                headers={"Content-Type": "text/html"},
            )
        if url == "https://depth.test/level1":
            return httpx.Response(
                200,
                text='<a href="/">Back Home</a><a href="/level2">L2</a><a href="/docs/d1.pdf">D1</a>',
                headers={"Content-Type": "text/html"},
            )
        if url == "https://depth.test/level2":
            return httpx.Response(
                200,
                text='<a href="/docs/d2_too_deep.pdf">D2</a>',
                headers={"Content-Type": "text/html"},
            )
        if url == "https://depth.test/docs/d1.pdf":
            if request.method == "GET":
                attempts["retry_pdf"] += 1
                if attempts["retry_pdf"] == 1:
                    return httpx.Response(503, text="Temporary Unavailable")
            return httpx.Response(200, content=valid_pdf, headers={"Content-Type": "application/pdf"})
        return httpx.Response(404, text="Not Found")

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    crawler = BFSCrawler(settings=temp_settings, client=client)
    res = crawler.crawl("https://depth.test/", max_depth=1, max_pages=10)

    assert visit_counts["https://depth.test/"] == 1
    assert visit_counts["https://depth.test/level1"] == 1
    assert "https://depth.test/level2" not in visit_counts
    assert [d.pdf_url for d in res.discovered_pdfs] == ["https://depth.test/docs/d1.pdf"]

    # Downloader retries transient 503 and succeeds on 2nd attempt
    downloader = PDFDownloader(settings=temp_settings, client=client)
    outcome = downloader.validate_and_download("https://depth.test/docs/d1.pdf")
    assert outcome.is_valid_pdf is True
    assert attempts["retry_pdf"] == 2


def test_bfs_no_pdfs_and_off_domain_redirect_blocked(temp_settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://clean.test/":
            return httpx.Response(
                200,
                text='<a href="/about">About</a><a href="/out">Redirect Out</a>',
                headers={"Content-Type": "text/html"},
            )
        if url == "https://clean.test/about":
            return httpx.Response(200, text="<p>No documents here.</p>", headers={"Content-Type": "text/html"})
        if url == "https://clean.test/out":
            return httpx.Response(302, headers={"Location": "https://evil.external.org/trap.html"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    crawler = BFSCrawler(settings=temp_settings, client=client)
    res = crawler.crawl("https://clean.test/", max_depth=1, max_pages=10)

    assert res.discovered_pdfs == []
    assert res.blocked_by_protection is False
    assert any("off-domain redirect" in e.message.lower() for e in res.errors)


def test_http403_sitemap_fallback_and_blocking(temp_settings) -> None:
    # HTTPX returns 403 on the page, but the official sitemap is accessible.
    def sm_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://sitemap-ok.test/robots.txt":
            return httpx.Response(200, text="Sitemap: https://sitemap-ok.test/sitemap.xml")
        if url == "https://sitemap-ok.test/sitemap.xml":
            return httpx.Response(
                200,
                text="<urlset><url><loc>https://sitemap-ok.test/reports/sm.pdf</loc></url></urlset>",
                headers={"Content-Type": "application/xml"},
            )
        return httpx.Response(403, text="Forbidden")

    sm_client = httpx.Client(transport=httpx.MockTransport(sm_handler), follow_redirects=False)
    crawler_sm = BFSCrawler(settings=temp_settings, client=sm_client)
    res_sm = crawler_sm.crawl("https://sitemap-ok.test/guidance", max_depth=0)
    assert [d.pdf_url for d in res_sm.discovered_pdfs] == ["https://sitemap-ok.test/reports/sm.pdf"]
    assert res_sm.discovered_pdfs[0].discovery_method == "sitemap"
    assert res_sm.blocked_by_protection is True

    def blocked_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            text="<!DOCTYPE html><html><head><title>Just a moment...</title></head></html>",
            headers={"Content-Type": "text/html", "cf-mitigated": "challenge", "server": "cloudflare"},
        )

    blocked_client = httpx.Client(transport=httpx.MockTransport(blocked_handler), follow_redirects=False)
    blocked_result = BFSCrawler(settings=temp_settings, client=blocked_client).crawl(
        "https://blocked.test/docs", max_depth=0
    )
    assert blocked_result.blocked_by_protection is True
    assert blocked_result.crawled_pages == []
    assert "https://blocked.test/docs" in blocked_result.blocked_pages
    assert any(error.error_type == "BLOCKED_403" for error in blocked_result.errors)


def test_same_pdf_on_multiple_pages_deduplicated_during_bfs(temp_settings) -> None:
    valid_pdf = make_pdf_bytes(["Shared methane guidance across pages."])

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://multi.test/":
            return httpx.Response(
                200,
                text='<a href="/p1">P1</a><a href="/p2">P2</a><a href="/shared.pdf">Shared</a>',
                headers={"Content-Type": "text/html"},
            )
        if url in {"https://multi.test/p1", "https://multi.test/p2"}:
            return httpx.Response(
                200,
                text='<a href="/shared.pdf#page=2">Shared Again</a>',
                headers={"Content-Type": "text/html"},
            )
        if url == "https://multi.test/shared.pdf":
            return httpx.Response(200, content=valid_pdf, headers={"Content-Type": "application/pdf"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    res = BFSCrawler(settings=temp_settings, client=client).crawl("https://multi.test/", max_depth=1, max_pages=10)
    assert len(res.crawled_pages) == 3
    assert [d.pdf_url for d in res.discovered_pdfs] == ["https://multi.test/shared.pdf"]
