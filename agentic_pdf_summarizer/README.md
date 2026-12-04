# DocSum

DocSum crawls websites for PDF links, validates and downloads new PDFs, extracts selectable text, generates structured summaries with BART, and records documents and workflow runs in SQLite.

## Features

- Bounded same-domain BFS crawling with a preview-only mode
- PDF response and `%PDF-` signature validation
- SQLite duplicate detection and summary reuse
- PyMuPDF extraction and optional hierarchical chunking for long documents
- BART summarization through Hugging Face inference, with optional local fallback
- FastAPI backend and React/TypeScript dashboard
- Reference-based BLEU/ROUGE and operational evaluation metrics
- Direct PDF URL and local PDF upload options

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
- View saved summaries and documents on Results & Registry.
- Use Manual PDF Input to process a directly accessible PDF URL or upload a local PDF.

## Evaluation

The Evaluation page automatically computes and displays the four mandatory metrics plus processing-time averages directly from SQLite records (without manual ground-truth entry):

1. **PDF Detection Rate**: Compares detected PDF URLs against the expected CCAC inventory (when CCAC documents are present) or discovered registry links.
2. **Download Success Rate**: Percentage of valid detected PDFs successfully saved (`Success` or `Previously downloaded`).
3. **SacreBLEU Score (BLEU-1 / BLEU-4 & Corpus BLEU-4)**: Calculated via `sacrebleu` (`13a` tokenizer) comparing generated summaries against source-grounded extractive references.
4. **ROUGE-L (F1 / Precision / Recall)**: Calculated via `rouge-score` (`use_stemmer=True`, `0–100` scale).
5. **Processing Time**: Download, extraction, summarization, total per-document, per-page, fresh run, and repeat-run reuse averages from SQLite.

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
