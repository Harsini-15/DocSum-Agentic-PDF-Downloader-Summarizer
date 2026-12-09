"""Hugging Face Inference API + BART summarization and structured summary formatting."""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from huggingface_hub import InferenceClient
from huggingface_hub.errors import HfHubHTTPError

from backend.config import Settings, get_settings

logger = logging.getLogger(__name__)
_LOCAL_BART_LOCK = threading.Lock()
_LOCAL_BART_CACHE: dict[str, tuple[Any, Any]] = {}

TECHNICAL_SIGNAL_PATTERN = re.compile(
    r"(\b\d+(?:\.\d+)?\s*(?:%|percent|ppm|ppb|kg|g|mg|kt|mt|tco2e|co2e|bar|psi|m3|scf|mwh|kwh|kw|mw|km|mm|°c|c)\b"
    r"|\b(?:iso|epa|ogmp|ccac|unep|ldar|tier\s*[1-5]|level\s*[1-5]|methodology|protocol|standard|emission\s+factor|"
    r"measurement|quantification|mitigation|compressor|pneumatic|flare|venting|fugitive|leak|valve|sensor|satellite)\b)",
    re.IGNORECASE,
)


@dataclass
class SummarizationOutcome:
    """Result of summarizing extracted PDF text with BART."""

    success: bool
    summary: str | None = None
    raw_bart_summary: str | None = None
    summarization_time_sec: float = 0.0
    error_message: str | None = None


BOILERPLATE_LINE_RE = re.compile(
    r"^(?:CCAC\s+(?:O&G\s+Methane\s+Partnership|OGMP).*|Modified:\s*[A-Za-z]+\s+\d{4}|Page\s+\d+\s+of\s+\d+|"
    r"SG\.?\s*\d+(?:\.\d+)*(?:/\d+)?|Table\s+of\s+Contents|.*\.{4,}.*\d+)$",
    re.IGNORECASE,
)


def _clean_text_for_summarization(text: str) -> str:
    """Strip repeating CCAC page headers, footers, and dotted TOC lines before BART chunking."""
    kept_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if BOILERPLATE_LINE_RE.match(line):
            continue
        kept_lines.append(line)
    cleaned = "\n".join(kept_lines)
    return cleaned if len(cleaned.split()) >= 30 else text


def _split_text_into_chunks(
    text: str,
    *,
    chunk_words: int = 500,
    max_chunks: int = 8,
    single_pass_word_limit: int = 650,
) -> list[str]:
    """Split long documents into balanced chunks for hierarchical BART map-reduce summarization."""
    raw_words = text.split()
    if len(raw_words) <= single_pass_word_limit:
        return [text]

    cleaned = _clean_text_for_summarization(text)
    words = cleaned.split()
    if len(words) <= single_pass_word_limit:
        return [cleaned]

    chunks = [
        " ".join(words[i : i + chunk_words])
        for i in range(0, len(words), chunk_words)
        if len(words[i : i + chunk_words]) >= 35
    ]
    if not chunks:
        return [cleaned]
    if len(chunks) > max_chunks:
        # Prioritize opening body chunks (after boilerplate), top technical-signal chunks, and conclusion
        must_keep = {0, 1, len(chunks) - 1}
        remaining_slots = max(0, max_chunks - len(must_keep))
        scored_middle = sorted(
            (
                (len(TECHNICAL_SIGNAL_PATTERN.findall(chunks[idx])), -idx, idx)
                for idx in range(2, len(chunks) - 1)
            ),
            reverse=True,
        )
        selected = set(must_keep)
        for _, _, idx in scored_middle[:remaining_slots]:
            selected.add(idx)
        chunks = [chunks[idx] for idx in sorted(selected)]
    return chunks


def _split_sentences(text: str) -> list[str]:
    cleaned = _clean_text_for_summarization(text)
    normalized = re.sub(r"\s+", " ", cleaned).strip()
    if not normalized:
        return []
    raw_sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", normalized)
    return [s.strip() for s in raw_sentences if len(s.strip()) >= 20]


def _derive_document_title(document_name: str, metadata_title: str | None, extracted_text: str) -> str:
    if metadata_title and len(metadata_title) >= 4:
        return metadata_title
    first_lines = [ln.strip() for ln in extracted_text.splitlines() if ln.strip()]
    if first_lines and 6 <= len(first_lines[0]) <= 120 and not first_lines[0].endswith("."):
        return first_lines[0]
    stem = document_name.rsplit(".", 1)[0]
    stem = re.sub(r"[_-]+", " ", stem).strip()
    return stem.title() if stem else document_name


def format_structured_summary(
    *,
    document_name: str,
    metadata_title: str | None,
    extracted_text: str,
    bart_summary: str,
) -> str:
    """Format BART's validated output and grounded document facts into the required 5-part structure."""
    title = _derive_document_title(document_name, metadata_title, extracted_text)
    overview = re.sub(r"\s+", " ", bart_summary).strip()

    bart_sentences = _split_sentences(overview)
    source_sentences = _split_sentences(extracted_text)

    # Key points: 3 to 5 non-duplicate grounded statements from BART output + high-signal source sentences
    key_points: list[str] = []
    seen_lower: set[str] = set()

    for sent in bart_sentences + source_sentences:
        cleaned = sent.strip().rstrip(".") + "."
        norm_key = re.sub(r"\W+", "", cleaned.lower())
        if norm_key and norm_key not in seen_lower:
            seen_lower.add(norm_key)
            key_points.append(cleaned)
        if len(key_points) >= 5:
            break

    while len(key_points) < 3 and source_sentences:
        # Fallback if BART returned a single long sentence
        candidate = source_sentences[len(key_points) % len(source_sentences)].strip()
        if candidate not in key_points:
            key_points.append(candidate)
        else:
            break

    if not key_points:
        key_points = [overview]

    # Important technical details: grounded verbatim sentences matching figures/standards/methodologies
    tech_details: list[str] = []
    seen_tech: set[str] = set()
    for sent in source_sentences:
        if TECHNICAL_SIGNAL_PATTERN.search(sent):
            norm_key = re.sub(r"\W+", "", sent.lower())
            if norm_key not in seen_tech:
                seen_tech.add(norm_key)
                tech_details.append(sent.strip())
        if len(tech_details) >= 4:
            break

    # Conclusion: concise single takeaway derived from BART's concluding sentence or document conclusion
    conclusion = ""
    for sent in reversed(source_sentences):
        lower = sent.lower()
        if any(kw in lower for kw in ("conclu", "recommend", "takeaway", "overall", "therefore", "summary")):
            conclusion = sent.strip()
            break
    if not conclusion:
        conclusion = bart_sentences[-1] if bart_sentences else overview

    key_points_block = "\n".join(f"- {pt}" for pt in key_points[:5])
    if tech_details:
        tech_block = "\n".join(f"- {td}" for td in tech_details)
    else:
        tech_block = "- No specific quantitative figures or technical standards were detected in the extracted text."

    return (
        f"Document title: {title}\n\n"
        f"Overview:\n{overview}\n\n"
        f"Key points:\n{key_points_block}\n\n"
        f"Important technical details:\n{tech_block}\n\n"
        f"Conclusion:\n{conclusion}"
    )


class BARTSummarizer:
    """Summarizes validated PDF text using Hugging Face Inference API + BART."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
        hf_token_override: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._external_client = client
        self._token = (
            hf_token_override.strip()
            if hf_token_override is not None
            else self.settings.hf_token
        )

    def _get_client(self) -> InferenceClient:
        if self._external_client is not None:
            return self._external_client
        return InferenceClient(token=self._token or None, timeout=45.0)

    def summarize(
        self,
        *,
        extracted_text: str,
        document_name: str,
        metadata_title: str | None = None,
    ) -> SummarizationOutcome:
        """Call Hugging Face Inference API with BART and format the validated summary.

        What it does: Sends extracted text to facebook/bart-large-cnn and formats a 5-part summary.
        Why it is needed: Produces concise, consistent individual summaries per PDF.
        Input: extracted_text (str), document_name (str), optional metadata_title (str).
        Output: SummarizationOutcome with success flag, formatted summary, timing, or error_message.
        """
        start_ts = time.perf_counter()

        if not self._token and self._external_client is None:
            return SummarizationOutcome(
                success=False,
                summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=(
                    "Hugging Face API token (HF_TOKEN) is not configured. "
                    "Set HF_TOKEN in .env or provide it in the request to summarize with facebook/bart-large-cnn."
                ),
            )

        client = self._get_client()
        max_retries = self.settings.max_retries
        last_error: str | None = None
        chunks = (
            _split_text_into_chunks(extracted_text)
            if self.settings.summarize_long_pdfs
            else [extracted_text]
        )
        word_count = len(extracted_text.split())
        min_len = min(55, max(10, word_count // 3))

        for attempt in range(max_retries + 1):
            try:
                if len(chunks) == 1:
                    raw_resp = client.summarization(
                        chunks[0],
                        model=self.settings.hf_bart_model,
                        generate_parameters={
                            "max_length": 220,
                            "min_length": min_len,
                            "do_sample": False,
                        },
                    )
                    bart_text = (
                        raw_resp.get("summary_text")
                        if isinstance(raw_resp, dict)
                        else getattr(raw_resp, "summary_text", "")
                    ) or ""
                    bart_text = bart_text.strip()
                else:
                    chunk_summaries: list[str] = []
                    for chunk in chunks:
                        chunk_min = min(35, max(12, len(chunk.split()) // 5))
                        resp = client.summarization(
                            chunk,
                            model=self.settings.hf_bart_model,
                            generate_parameters={
                                "max_length": 110,
                                "min_length": chunk_min,
                                "do_sample": False,
                            },
                        )
                        part = (
                            resp.get("summary_text")
                            if isinstance(resp, dict)
                            else getattr(resp, "summary_text", "")
                        ) or ""
                        if part.strip():
                            chunk_summaries.append(part.strip())
                    combined_notes = " ".join(chunk_summaries).strip()
                    if not combined_notes:
                        bart_text = ""
                    else:
                        reduce_resp = client.summarization(
                            combined_notes,
                            model=self.settings.hf_bart_model,
                            generate_parameters={
                                "max_length": 230,
                                "min_length": min(65, max(20, len(combined_notes.split()) // 4)),
                                "do_sample": False,
                            },
                        )
                        bart_text = (
                            (
                                reduce_resp.get("summary_text")
                                if isinstance(reduce_resp, dict)
                                else getattr(reduce_resp, "summary_text", "")
                            )
                            or ""
                        ).strip() or combined_notes

                if not bart_text:
                    return SummarizationOutcome(
                        success=False,
                        summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                        error_message="BART returned an empty summary response.",
                    )

                structured = format_structured_summary(
                    document_name=document_name,
                    metadata_title=metadata_title,
                    extracted_text=extracted_text,
                    bart_summary=bart_text,
                )
                return SummarizationOutcome(
                    success=True,
                    summary=structured,
                    raw_bart_summary=bart_text,
                    summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                )
            except HfHubHTTPError as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                if status_code in {429, 502, 503, 504} and attempt < max_retries:
                    last_error = f"Hugging Face Inference API temporary HTTP {status_code}: {exc}"
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if (
                    status_code in {402, 403, 404, 410, 429, 502, 503, 504}
                    and self.settings.enable_local_bart_fallback
                    and self._external_client is None
                ):
                    logger.warning(
                        "Hugging Face Inference API returned HTTP %s; "
                        "falling back to local %s.",
                        status_code,
                        self.settings.hf_bart_model,
                    )
                    return self._summarize_locally(
                        extracted_text=extracted_text,
                        document_name=document_name,
                        metadata_title=metadata_title,
                        min_len=min_len,
                        start_ts=start_ts,
                    )
                if status_code in {401, 403}:
                    return SummarizationOutcome(
                        success=False,
                        summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                        error_message=(
                            f"Hugging Face Inference API authentication failed (HTTP {status_code}). "
                            "Verify your HF_TOKEN has Inference Providers permission."
                        ),
                    )
                return SummarizationOutcome(
                    success=False,
                    summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                    error_message=f"Hugging Face Inference API error: {exc}",
                )
            except Exception as exc:
                last_error = f"Summarization request failed: {exc}"
                if attempt < max_retries:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                if self.settings.enable_local_bart_fallback and self._external_client is None:
                    logger.warning(
                        "Hugging Face Inference API request failed (%s); falling back to local %s.",
                        exc,
                        self.settings.hf_bart_model,
                    )
                    return self._summarize_locally(
                        extracted_text=extracted_text,
                        document_name=document_name,
                        metadata_title=metadata_title,
                        min_len=min_len,
                        start_ts=start_ts,
                    )
                return SummarizationOutcome(
                    success=False,
                    summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                    error_message=last_error,
                )

        return SummarizationOutcome(
            success=False,
            summarization_time_sec=round(time.perf_counter() - start_ts, 4),
            error_message=last_error or "Summarization failed after retries.",
        )

    def _summarize_locally(
        self,
        *,
        extracted_text: str,
        document_name: str,
        metadata_title: str | None,
        min_len: int,
        start_ts: float,
    ) -> SummarizationOutcome:
        """Run local facebook/bart-large-cnn via transformers when HF Inference API is unavailable/402."""
        try:
            import torch
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        except ImportError:
            return SummarizationOutcome(
                success=False,
                summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=(
                    "Hugging Face Inference API returned 402 Payment Required, and local "
                    "transformers/torch are not installed. Run: "
                    ".\\.venv\\Scripts\\python.exe -m pip install transformers torch"
                ),
            )

        model_name = self.settings.hf_bart_model
        try:
            with _LOCAL_BART_LOCK:
                if model_name not in _LOCAL_BART_CACHE:
                    logger.info("Loading local BART model '%s'...", model_name)
                    try:
                        tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=True)
                        model = AutoModelForSeq2SeqLM.from_pretrained(model_name, local_files_only=True)
                    except OSError:
                        tokenizer = AutoTokenizer.from_pretrained(model_name)
                        model = AutoModelForSeq2SeqLM.from_pretrained(model_name)
                    model.eval()
                    if getattr(model, "generation_config", None) is not None:
                        model.generation_config.max_length = None
                    _LOCAL_BART_CACHE[model_name] = (tokenizer, model)
                tokenizer, model = _LOCAL_BART_CACHE[model_name]

            chunks = (
                _split_text_into_chunks(extracted_text)
                if self.settings.summarize_long_pdfs
                else [extracted_text]
            )

            def _generate_local(text_block: str, max_new: int, min_new: int, beams: int) -> str:
                inputs = tokenizer(
                    text_block,
                    return_tensors="pt",
                    truncation=True,
                    max_length=self.settings.bart_max_input_tokens,
                )
                with torch.no_grad():
                    summary_ids = model.generate(
                        inputs["input_ids"],
                        attention_mask=inputs.get("attention_mask"),
                        max_new_tokens=max_new,
                        min_new_tokens=min_new,
                        num_beams=beams,
                        do_sample=False,
                    )
                return tokenizer.decode(summary_ids[0], skip_special_tokens=True).strip()

            if len(chunks) == 1:
                bart_text = _generate_local(chunks[0], max_new=220, min_new=min_len, beams=2)
            else:
                chunk_summaries: list[str] = []
                for chunk in chunks:
                    chunk_min = min(30, max(12, len(chunk.split()) // 8))
                    part = _generate_local(chunk, max_new=95, min_new=chunk_min, beams=1)
                    if part:
                        chunk_summaries.append(part)
                combined_notes = " ".join(chunk_summaries).strip()
                if not combined_notes:
                    bart_text = ""
                else:
                    reduce_min = min(90, max(35, len(combined_notes.split()) // 2))
                    bart_text = _generate_local(combined_notes, max_new=240, min_new=reduce_min, beams=2)
                    if not bart_text:
                        bart_text = combined_notes
            if not bart_text:
                return SummarizationOutcome(
                    success=False,
                    summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                    error_message="Local BART model returned an empty summary.",
                )

            structured = format_structured_summary(
                document_name=document_name,
                metadata_title=metadata_title,
                extracted_text=extracted_text,
                bart_summary=bart_text,
            )
            return SummarizationOutcome(
                success=True,
                summary=structured,
                raw_bart_summary=bart_text,
                summarization_time_sec=round(time.perf_counter() - start_ts, 4),
            )
        except Exception as exc:
            return SummarizationOutcome(
                success=False,
                summarization_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=f"Local BART summarization failed: {exc}",
            )
