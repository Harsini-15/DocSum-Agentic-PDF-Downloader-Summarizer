"""Semantic comparison of BART summaries vs. human reference summaries using all-MiniLM-L6-v2."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

logger = logging.getLogger(__name__)

COMPARISON_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, tuple[Any, Any]] = {}


def _normalize(text: str) -> str:
    cleaned = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _load_comparison_model(model_name: str = COMPARISON_MODEL_NAME) -> tuple[Any, Any]:
    from transformers import AutoModel, AutoTokenizer

    with _MODEL_LOCK:
        if model_name not in _MODEL_CACHE:
            try:
                tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=True)
                model = AutoModel.from_pretrained(model_name, local_files_only=True)
            except OSError:
                tokenizer = AutoTokenizer.from_pretrained(model_name)
                model = AutoModel.from_pretrained(model_name)
            model.eval()
            _MODEL_CACHE[model_name] = (tokenizer, model)
        return _MODEL_CACHE[model_name]


def _mean_pool(last_hidden_state: Any, attention_mask: Any) -> Any:
    import torch

    mask_expanded = attention_mask.unsqueeze(-1).expand(last_hidden_state.size()).float()
    sum_embeddings = torch.sum(last_hidden_state * mask_expanded, dim=1)
    sum_mask = torch.clamp(mask_expanded.sum(dim=1), min=1e-9)
    return sum_embeddings / sum_mask


def compute_semantic_similarity_scores(
    pairs: list[dict[str, str]],
    *,
    model_name: str = COMPARISON_MODEL_NAME,
) -> dict[str, Any]:
    """Compare BART summaries against human references using sentence-transformers/all-MiniLM-L6-v2."""
    valid_pairs = [
        (
            p.get("document_name") or "Unnamed document",
            _normalize(p.get("generated_summary") or ""),
            _normalize(p.get("reference_summary") or ""),
        )
        for p in pairs
    ]
    valid_pairs = [(n, g, r) for (n, g, r) in valid_pairs if g and r]

    if not valid_pairs:
        return {
            "model_name": model_name,
            "evaluated_count": 0,
            "average_semantic_similarity": None,
            "per_document": [],
            "note": "Select summarized PDFs to compute semantic similarity.",
        }

    try:
        import torch
        import torch.nn.functional as F

        tokenizer, model = _load_comparison_model(model_name)
        gen_texts = [g for _, g, _ in valid_pairs]
        ref_texts = [r for _, _, r in valid_pairs]

        with torch.no_grad():
            gen_inp = tokenizer(gen_texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
            ref_inp = tokenizer(ref_texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
            gen_emb = F.normalize(
                _mean_pool(model(**gen_inp).last_hidden_state, gen_inp["attention_mask"]), p=2, dim=1
            )
            ref_emb = F.normalize(
                _mean_pool(model(**ref_inp).last_hidden_state, ref_inp["attention_mask"]), p=2, dim=1
            )
            sims = torch.sum(gen_emb * ref_emb, dim=1).tolist()

        per_document = []
        for (doc_name, _, _), sim in zip(valid_pairs, sims):
            pct = round(max(0.0, min(100.0, float(sim) * 100.0)), 2)
            per_document.append({"document_name": doc_name, "semantic_similarity": pct})

        avg_sim = round(sum(d["semantic_similarity"] for d in per_document) / len(per_document), 2)
        return {
            "model_name": model_name,
            "evaluated_count": len(per_document),
            "average_semantic_similarity": avg_sim,
            "per_document": per_document,
        }
    except Exception as exc:
        logger.warning("Semantic comparison model (%s) unavailable: %s", model_name, exc)
        return {
            "model_name": model_name,
            "evaluated_count": 0,
            "average_semantic_similarity": None,
            "per_document": [],
            "note": f"Semantic comparison model unavailable: {exc}",
        }
