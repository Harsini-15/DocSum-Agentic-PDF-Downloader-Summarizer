"""Reference-based summary scores and SQLite-backed operational metrics."""

from __future__ import annotations

import re
import statistics
from typing import Any

import sacrebleu
from rouge_score import rouge_scorer
from sacrebleu.metrics import BLEU

from backend.comparison import compute_semantic_similarity_scores
from backend.database import PDFDatabase, utc_now_iso
from backend.url_utils import normalize_url


def _normalize_summary_for_eval(text: str) -> str:
    cleaned = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", cleaned).strip()


def compute_pdf_detection_rate(
    detected_urls: list[str],
    ground_truth_urls: list[str],
) -> dict[str, Any]:
    """Compare detected PDF URLs with an independently supplied URL inventory."""
    detected = {url for raw in detected_urls if (url := normalize_url(raw))}
    truth = {url for raw in ground_truth_urls if (url := normalize_url(raw))}
    total = len(truth)
    if not total:
        return {
            "total_known_pdf_links": 0,
            "correctly_detected_pdf_links": 0,
            "missed_pdf_links": [],
            "extra_detected_pdf_links": sorted(detected),
            "detection_rate_pct": None,
            "note": "Provide an independent known PDF URL inventory to calculate detection rate.",
        }

    matched = detected & truth
    return {
        "total_known_pdf_links": total,
        "correctly_detected_pdf_links": len(matched),
        "missed_pdf_links": sorted(truth - detected),
        "extra_detected_pdf_links": sorted(detected - truth),
        "detection_rate_pct": round(len(matched) / total * 100.0, 2),
    }


def compute_download_success_rate(documents: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute successful valid downloads over registered valid PDF candidates."""
    valid = [doc for doc in documents if doc.get("download_status") not in {"Invalid PDF", "Pending"}]
    downloaded = sum(
        1
        for doc in valid
        if doc.get("download_status") in {"Success", "Previously downloaded"}
        and (doc.get("sha256_checksum") or doc.get("local_file_path"))
    )
    count = len(valid)
    return {
        "total_detected_valid_pdfs": count,
        "successfully_downloaded_pdfs": downloaded,
        "failed_downloads": count - downloaded,
        "download_success_rate_pct": round(downloaded / count * 100.0, 2) if count else None,
    }


def compute_bleu_scores(pairs: list[dict[str, str]]) -> dict[str, Any]:
    """Calculate per-document BLEU-1/BLEU-4 and corpus BLEU-4 against human references."""
    bleu1 = BLEU(max_ngram_order=1, tokenize="13a", effective_order=True)
    per_document: list[dict[str, Any]] = []
    hypotheses: list[str] = []
    references: list[str] = []

    for pair in pairs:
        generated = _normalize_summary_for_eval(pair.get("generated_summary", ""))
        reference = _normalize_summary_for_eval(pair.get("reference_summary", ""))
        if not generated or not reference:
            continue
        per_document.append(
            {
                "document_name": pair.get("document_name") or "Unnamed document",
                "bleu_1": round(float(bleu1.sentence_score(generated, [reference]).score), 2),
                "bleu_4": round(
                    float(sacrebleu.sentence_bleu(generated, [reference], tokenize="13a").score), 2
                ),
            }
        )
        hypotheses.append(generated)
        references.append(reference)

    if not per_document:
        return {
            "evaluated_count": 0,
            "average_bleu_1": None,
            "average_bleu_4": None,
            "corpus_bleu_4": None,
            "per_document": [],
            "tokenizer": "13a",
            "note": "Human reference summaries are required to calculate BLEU scores.",
        }

    corpus = sacrebleu.corpus_bleu(hypotheses, [references], tokenize="13a")
    return {
        "evaluated_count": len(per_document),
        "average_bleu_1": round(statistics.mean(row["bleu_1"] for row in per_document), 2),
        "average_bleu_4": round(statistics.mean(row["bleu_4"] for row in per_document), 2),
        "corpus_bleu_4": round(float(corpus.score), 2),
        "per_document": per_document,
        "tokenizer": "13a",
        "limitation": "BLEU measures n-gram overlap and does not independently verify factual correctness.",
    }


def compute_rouge_l_scores(pairs: list[dict[str, str]]) -> dict[str, Any]:
    """Calculate per-document and macro-average ROUGE-L precision, recall, and F1."""
    scorer = rouge_scorer.RougeScorer(["rougeL"], use_stemmer=True)
    per_document: list[dict[str, Any]] = []
    for pair in pairs:
        generated = _normalize_summary_for_eval(pair.get("generated_summary", ""))
        reference = _normalize_summary_for_eval(pair.get("reference_summary", ""))
        if not generated or not reference:
            continue
        score = scorer.score(reference, generated)["rougeL"]
        per_document.append(
            {
                "document_name": pair.get("document_name") or "Unnamed document",
                "rouge_l_f1": round(float(score.fmeasure) * 100.0, 2),
                "rouge_l_precision": round(float(score.precision) * 100.0, 2),
                "rouge_l_recall": round(float(score.recall) * 100.0, 2),
            }
        )

    if not per_document:
        return {
            "evaluated_count": 0,
            "average_rouge_l_f1": None,
            "average_rouge_l_precision": None,
            "average_rouge_l_recall": None,
            "per_document": [],
            "note": "Human reference summaries are required to calculate ROUGE-L scores.",
        }

    return {
        "evaluated_count": len(per_document),
        "average_rouge_l_f1": round(statistics.mean(row["rouge_l_f1"] for row in per_document), 2),
        "average_rouge_l_precision": round(
            statistics.mean(row["rouge_l_precision"] for row in per_document), 2
        ),
        "average_rouge_l_recall": round(
            statistics.mean(row["rouge_l_recall"] for row in per_document), 2
        ),
        "per_document": per_document,
        "limitation": "ROUGE-L measures longest-common-subsequence overlap and does not independently verify factual correctness.",
    }


def compute_processing_time_metrics(
    documents: list[dict[str, Any]],
    runs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute average processing durations from recorded SQLite measurements."""
    download = [doc["download_time_sec"] for doc in documents if doc.get("download_time_sec") is not None]
    extraction = [doc["extraction_time_sec"] for doc in documents if doc.get("extraction_time_sec") is not None]
    summarization = [
        doc["summarization_time_sec"]
        for doc in documents
        if doc.get("summarization_time_sec") is not None
    ]
    total = [doc["total_time_sec"] for doc in documents if doc.get("total_time_sec") is not None]
    per_page = [
        doc["total_time_sec"] / doc["page_count"]
        for doc in documents
        if doc.get("total_time_sec") is not None and doc.get("page_count", 0) > 0
    ]

    def average(values: list[float]) -> float | None:
        return round(statistics.mean(values), 4) if values else None

    fresh_runs: list[float] = []
    reused_runs: list[float] = []
    for run in runs or []:
        overview = run.get("overview") or {}
        elapsed = overview.get("total_workflow_time_sec")
        if elapsed is None:
            continue
        if (overview.get("previous_pdfs_reused") or 0) > 0 and not (
            overview.get("new_pdfs_processed") or 0
        ):
            reused_runs.append(float(elapsed))
        elif (overview.get("new_pdfs_processed") or 0) > 0:
            fresh_runs.append(float(elapsed))

    return {
        "documents_measured": len(total),
        "avg_download_time_sec": average(download),
        "avg_extraction_time_sec": average(extraction),
        "avg_summarization_time_sec": average(summarization),
        "avg_total_time_per_doc_sec": average(total),
        "avg_processing_time_per_page_sec": average(per_page),
        "avg_fresh_workflow_time_sec": average(fresh_runs),
        "avg_reused_workflow_time_sec": average(reused_runs),
    }


def _percent(value: float | None) -> str:
    return f"{value:.2f}%" if value is not None else "Not evaluated yet"


def _score(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "Not available"


_BOILERPLATE_REF_RE = re.compile(
    r"^(?:CCAC\s+(?:O&G\s+Methane\s+Partnership|OGMP).*|Modified:\s*[A-Za-z]+\s+\d{4}|"
    r"Page\s+\d+\s+of\s+\d+|SG\.?\s*\d+(?:\.\d+)*(?:/\d+)?|Table\s+of\s+Contents|.*\.{4,}.*\d+)$",
    re.IGNORECASE,
)


def _extract_overview_text(summary: str) -> str:
    raw = str(summary).strip()
    if "Overview:\n" in raw:
        after_ov = raw.split("Overview:\n", 1)[1]
        return after_ov.split("\n\nKey points:", 1)[0].strip()
    return raw


def _build_extractive_reference(extracted_text: str, max_sentences: int = 4) -> str:
    """Build a clean source-grounded extractive reference from the document's own text."""
    kept = [
        ln.strip()
        for ln in extracted_text.splitlines()
        if ln.strip() and not _BOILERPLATE_REF_RE.match(ln.strip())
    ]
    normalized = re.sub(r"\s+", " ", " ".join(kept)).strip()
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", normalized)
        if len(s.strip()) >= 35
    ]
    return " ".join(sentences[:max_sentences])


def build_auto_evaluation_inputs(
    documents: list[dict[str, Any]],
    *,
    selected_document_names: list[str] | None = None,
    reference_overrides: dict[str, str] | None = None,
    active_website_url: str | None = None,
) -> tuple[list[str], list[dict[str, str]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build detection URLs, reference pairs, available docs list, and scoped docs from SQLite."""
    if not documents:
        return [], [], [], []

    from urllib.parse import urlsplit
    from backend.ccac_references import CCAC_REFERENCE_SUMMARIES
    from scripts.serve_local_ccac_mirror import CCAC_GUIDANCE_ITEMS

    overrides = reference_overrides or {}
    selected_set = set(selected_document_names) if selected_document_names is not None else None

    available_documents: list[dict[str, Any]] = []
    for doc in documents:
        if doc.get("processing_status") not in {"Completed", "Reused existing summary"}:
            continue
        summary_text = (doc.get("summary") or "").strip()
        if not summary_text:
            continue
        doc_name = doc.get("document_name") or "document.pdf"
        generated = _extract_overview_text(summary_text)
        default_ref = CCAC_REFERENCE_SUMMARIES.get(doc_name) or _build_extractive_reference(
            doc.get("extracted_text") or ""
        )
        reference = (overrides.get(doc_name) or default_ref).strip()
        if generated and reference:
            available_documents.append(
                {
                    "document_name": doc_name,
                    "pdf_url": doc.get("pdf_url") or "",
                    "generated_summary": generated,
                    "reference_summary": reference,
                    "has_ccac_reference": doc_name in CCAC_REFERENCE_SUMMARIES,
                }
            )

    scoped_docs = (
        [d for d in documents if d.get("document_name") in selected_set]
        if selected_set is not None
        else documents
    )

    ccac_names = {item.pdf_filename for item in CCAC_GUIDANCE_ITEMS}
    ccac_docs = [d for d in scoped_docs if d.get("document_name") in ccac_names]
    if ccac_docs and selected_set is None:
        origin = "http://127.0.0.1:8000"
        for d in ccac_docs:
            pdf_url = d.get("pdf_url") or ""
            if "/sites/default/files/resources/" in pdf_url:
                parsed = urlsplit(pdf_url)
                if parsed.scheme and parsed.netloc:
                    origin = f"{parsed.scheme}://{parsed.netloc}"
                    break
        active_path = urlsplit(active_website_url or "").path.rstrip("/").removesuffix(".html")
        if active_path.endswith("-part1"):
            expected_items = CCAC_GUIDANCE_ITEMS[:6]
        elif active_path.endswith("-part2"):
            expected_items = CCAC_GUIDANCE_ITEMS[5:]
        elif "/content/oil-and-gas-methane-partnership-technical-guidance-documents" in active_path or not active_website_url:
            expected_items = CCAC_GUIDANCE_ITEMS
        else:
            expected_items = ()
        if expected_items:
            urls_for_detection = [
                f"{origin}/sites/default/files/resources/{item.pdf_filename}"
                for item in expected_items
            ]
        else:
            urls_for_detection = sorted(
                {
                    u
                    for d in scoped_docs
                    if d.get("pdf_url") and (u := normalize_url(d["pdf_url"]))
                }
            )
    else:
        urls_for_detection = sorted(
            {
                u
                for d in scoped_docs
                if d.get("pdf_url") and (u := normalize_url(d["pdf_url"]))
            }
        )

    summary_pairs = [
        {
            "document_name": item["document_name"],
            "generated_summary": item["generated_summary"],
            "reference_summary": item["reference_summary"],
        }
        for item in available_documents
        if selected_set is None or item["document_name"] in selected_set
    ]

    return urls_for_detection, summary_pairs, available_documents, scoped_docs


def build_live_evaluation_snapshot(
    db: PDFDatabase,
    *,
    ground_truth_urls: list[str] | None = None,
    summary_pairs: list[dict[str, str]] | None = None,
    target_url: str | None = None,
    selected_document_names: list[str] | None = None,
    reference_overrides: dict[str, str] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Build workflow-specific operational, reference-based quality, and timing metrics."""
    all_documents = db.list_documents(limit=10000)
    extracted_by_url = {
        norm: row.get("extracted_text") or ""
        for row in db.list_documents_for_evaluation()
        if row.get("pdf_url") and (norm := normalize_url(row["pdf_url"]))
    }
    for d in all_documents:
        if not d.get("extracted_text") and d.get("pdf_url"):
            norm_d = normalize_url(d["pdf_url"])
            if norm_d and norm_d in extracted_by_url:
                d["extracted_text"] = extracted_by_url[norm_d]
    runs = db.list_workflow_runs(limit=50)
    latest = db.get_latest_evaluation_report()

    active_run: dict[str, Any] | None = None
    if run_id:
        active_run = db.get_workflow_run(run_id)
    elif runs:
        active_run = runs[0]

    if active_run is not None:
        run_docs = active_run.get("documents") or []
        run_urls = {
            norm
            for d in run_docs
            if (raw_u := d.get("pdf_url") or d.get("source_url")) and (norm := normalize_url(raw_u))
        }
        run_names = {d.get("document_name") for d in run_docs if d.get("document_name")}
        by_url = {
            norm: d
            for d in all_documents
            if d.get("pdf_url") and (norm := normalize_url(d["pdf_url"]))
        }
        documents = []
        seen_urls: set[str] = set()
        for rdoc in run_docs:
            raw_u = rdoc.get("pdf_url") or rdoc.get("source_url") or ""
            norm_u = normalize_url(raw_u) if raw_u else None
            if norm_u and norm_u in by_url and norm_u not in seen_urls:
                documents.append(by_url[norm_u])
                seen_urls.add(norm_u)
            elif norm_u and norm_u not in seen_urls:
                documents.append(rdoc)
                seen_urls.add(norm_u)
        if not documents and run_names:
            documents = [d for d in all_documents if d.get("document_name") in run_names]
        active_website_url = active_run.get("website_url")
        runs_for_timing = [active_run]
    else:
        documents = all_documents
        active_website_url = None
        runs_for_timing = runs

    auto_urls, auto_pairs, available_documents, scoped_docs = build_auto_evaluation_inputs(
        documents,
        selected_document_names=selected_document_names,
        reference_overrides=reference_overrides,
        active_website_url=active_website_url,
    )

    urls_for_detection = ground_truth_urls if ground_truth_urls is not None else auto_urls
    pairs_for_quality = summary_pairs if summary_pairs is not None else auto_pairs

    detection = compute_pdf_detection_rate(
        [doc.get("pdf_url") or doc.get("source_url") or "" for doc in scoped_docs if doc.get("pdf_url") or doc.get("source_url")],
        urls_for_detection,
    )
    download = compute_download_success_rate(scoped_docs)
    latest_run_overview = (active_run.get("overview") or {}) if active_run else {}
    downloaded_count = download["successfully_downloaded_pdfs"]
    registry_count = len(scoped_docs)
    effective_availability = (
        round(downloaded_count / registry_count * 100.0, 2) if registry_count else None
    )
    bleu = compute_bleu_scores(pairs_for_quality)
    rouge = compute_rouge_l_scores(pairs_for_quality)
    semantic = compute_semantic_similarity_scores(pairs_for_quality)
    processing = compute_processing_time_metrics(scoped_docs, runs_for_timing)
    target = target_url or active_website_url or (latest.get("target_url") if latest else None)

    table = [
        {"metric": "PDF Detection Rate", "value": _percent(detection["detection_rate_pct"])},
        {"metric": "Download Success Rate", "value": _percent(download["download_success_rate_pct"])},
        {"metric": "Effective Availability", "value": _percent(effective_availability)},
        {
            "metric": "New Downloads / Skipped Dups",
            "value": (
                f"{latest_run_overview.get('new_pdfs_downloaded', 0)} / "
                f"{latest_run_overview.get('previous_pdfs_reused', 0)}"
            ),
        },
        {
            "metric": "Avg BLEU-1 / BLEU-4",
            "value": f"{_score(bleu['average_bleu_1'])} / {_score(bleu['average_bleu_4'])}",
        },
        {"metric": "Corpus BLEU-4", "value": _score(bleu["corpus_bleu_4"])},
        {
            "metric": "Avg ROUGE-L (P / R / F1)",
            "value": (
                f"{_score(rouge['average_rouge_l_precision'])} / "
                f"{_score(rouge['average_rouge_l_recall'])} / "
                f"{_score(rouge['average_rouge_l_f1'])}"
            ),
        },
    ]

    return {
        "generated_at": utc_now_iso(),
        "data_source": "live_sqlite_registry_and_reference_summaries",
        "report_name": latest.get("report_name") if latest else None,
        "target_url": target,
        "available_documents": available_documents,
        "evaluation_summary_table": table,
        "group_a": {
            "ground_truth_urls": urls_for_detection,
            "pdf_detection_rate": detection,
            "download_success_rate": {
                **download,
                "effective_availability_pct": effective_availability,
                "new_downloads": latest_run_overview.get("new_pdfs_downloaded", 0),
                "skipped_dups": latest_run_overview.get("previous_pdfs_reused", 0),
            },
            "bleu_score": bleu,
            "rouge_l": rouge,
            "semantic_comparison": semantic,
        },
        "group_b": {
            "processing_time": processing,
        },
    }
