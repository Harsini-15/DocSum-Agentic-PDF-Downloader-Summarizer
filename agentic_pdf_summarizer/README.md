# DocSum

DocSum crawls websites for PDF links, validates and downloads new PDFs, extracts selectable text, generates structured summaries with BART, and records documents and workflow runs in SQLite.

## Features

- Dynamic priority-guided same-domain BFS crawling with a preview-only mode
- PDF response and `%PDF-` signature validation
- SQLite duplicate detection and summary reuse
- PyMuPDF extraction and hierarchical technical-signal chunking for long documents
- BART summarization through Hugging Face inference, with local fallback
- Downloadable `.txt` summary export (`GET /documents/{doc_id}/summary`)
- FastAPI backend and React/TypeScript dashboard
- Reference-based SacreBLEU, ROUGE-L, `all-MiniLM-L6-v2` semantic similarity, and operational evaluation metrics

The crawler uses ordinary HTTP requests and reports HTTP 403 blocks instead of launching browser automation. An accessible sitemap can be used as an additional source of links. Selenium, Playwright, and hard-coded site-specific seed fallbacks are not part of the application.

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Add `HF_TOKEN` for hosted BART summarization to `.env`, then start the server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. For a built-in frontend, build once from `frontend`:

```powershell
npm install
npm run build
```

## Use

- Enter a public website URL and choose **Start Crawl** to preview discovered PDF links without downloading.
- Choose **Process PDFs** to run the full workflow and follow progress on the Workflow page.
- View and download saved summaries (`.txt`) and PDFs on **Results & Registry**.
- Use **Manual PDF Input** at the bottom of Submit URL to process a direct PDF URL or upload a local PDF.
- Three built-in CCAC test pages are served for duplicate-detection verification:
  - `/content/oil-and-gas-methane-partnership-technical-guidance-documents` (all 10 PDFs)
  - `/content/oil-and-gas-methane-partnership-technical-guidance-documents-part1` (first 6 PDFs: TGD1–TGD6)
  - `/content/oil-and-gas-methane-partnership-technical-guidance-documents-part2` (5 PDFs: TGD6–TGD9 & Appendix A, overlapping on TGD6)

## Evaluation

The Evaluation page automatically computes and displays the four mandatory metrics plus processing-time averages directly from SQLite records (without manual ground-truth entry):

1. **PDF Detection Rate**: Compares detected PDF URLs against the expected CCAC inventory (when CCAC documents are present) or discovered registry links.
2. **Download Success Rate**: Percentage of valid detected PDFs successfully saved (`Success` or `Previously downloaded`).
3. **SacreBLEU Score (BLEU-1 / BLEU-4 & Corpus BLEU-4)**: Calculated via `sacrebleu` (`13a` tokenizer) comparing generated summaries against human reference drafts.
4. **ROUGE-L (F1 / Precision / Recall)**: Calculated via `rouge-score` (`use_stemmer=True`, `0–100` scale).
5. **Semantic Similarity (`all-MiniLM-L6-v2`)**: Cosine similarity comparing BART summaries against human references using `sentence-transformers/all-MiniLM-L6-v2`.
6. **Processing Time**: Download, extraction, summarization, total per-document, per-page, fresh run, and repeat-run reuse averages from SQLite.

For faster runs, keep crawl depth/page limits modest, process only necessary sites, use a hosted summarization model appropriate to the available inference quota, and reuse SQLite summaries on repeat crawls. Local BART fallback can be slow on CPU; disable it when hosted inference is preferred and available. Long-PDF hierarchical chunking increases model calls and processing time.

## Architecture and technology choices

See the [Developer Manual](DEVELOPER_MANUAL.md) for the system architecture diagram, technology trade-offs, API endpoints, workflow design, and project layout. See the [User Manual](USER_MANUAL.md) for setup, usage, configuration, and troubleshooting.

In brief, FastAPI/Pydantic provides a typed API; LangGraph makes workflow stages and failures observable; HTTPX and BeautifulSoup keep crawling lightweight without browser dependencies; SQLite makes the single-user application simple to install; PyMuPDF extracts text; BART produces abstractive summaries; and SacreBLEU plus rouge-score calculate reference-based evaluation metrics locally. These choices favor local simplicity and explicit pipeline behavior, not universal superiority: JavaScript-only pages need a different crawler, image-only PDFs need OCR, and multi-user deployments may need a server database.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Frontend type-check and production build:

```powershell
cd frontend
npm run build
```
