# DocSum Developer Manual

## Overview

DocSum is a local-first PDF collection and summarization application. A React/TypeScript interface sends bounded website crawls and processing requests to FastAPI. LangGraph coordinates the PDF workflow, SQLite stores document and run state, and PyMuPDF plus BART handle extraction and summarization.

## System architecture

```mermaid
flowchart LR
    User[User] --> UI[React + TypeScript UI]
    UI --> API[FastAPI REST API]
    API --> Graph[LangGraph workflow]
    Graph --> Crawl[HTTPX BFS crawler]
    Crawl --> Site[Website]
    Crawl --> Check[PDF discovery and validation]
    Check --> DB[(SQLite registry)]
    Check --> Download[HTTPX PDF downloader]
    Download --> Files[Local PDF storage]
    Download --> Extract[PyMuPDF text extraction]
    Files --> Extract
    Extract --> Summary[BART summarizer]
    Summary --> HF[Hugging Face Inference API]
    Summary --> DB
    Extract --> DB
    Graph --> DB
    UI --> Eval[Reference summaries + expected PDF URL list]
    Eval --> Scores[SacreBLEU + ROUGE-L metrics]
    DB --> Eval
    Scores --> DB
    DB --> API
    API --> UI
```

### Technologies and design choices

| Technology | Use | Why it fits this project / trade-off |
|---|---|---|
| Python | Backend implementation | Mature HTTP, PDF, and ML ecosystem; easy to test and operate locally. |
| FastAPI + Pydantic | REST API and input/output validation | Typed request validation and OpenAPI docs with little framework overhead. |
| LangGraph | Explicit workflow state and routing | Makes stages, failures, retries, and run observability explicit; a simple linear script would be smaller but less expressive for per-document outcomes. |
| HTTPX + BeautifulSoup + dynamic BFS | Website retrieval and link traversal | Priority-guided BFS scores technical/resource links and adapts depth/page budgets automatically; lightweight HTTP fetching without browser overhead. |
| SQLite | Document registry, workflow runs, and evaluation history | No database server or setup required, ideal for a single-user/local application; multi-user deployments may need a server database. |
| PyMuPDF | PDF text and metadata extraction | Fast native PDF parsing with page-level output; scanned-image OCR is not included. |
| Hugging Face BART | Structured abstractive summaries | Reuses a summarization model with technical-signal chunk selection and local fallback. |
| SacreBLEU + rouge-score + `all-MiniLM-L6-v2` | Reference-based & semantic evaluation | Computes BLEU-1/BLEU-4, ROUGE-L, and semantic cosine similarity locally against human reference drafts. |
| React + TypeScript + Vite | Web dashboard | Component-based UI with typed API contracts and a fast development/build loop. |
| pytest | Backend tests | Covers deterministic URL, crawler, downloader, workflow, and API behavior. |

The crawler and downloader use ordinary HTTP. A 403 response is reported honestly; accessible sitemap listings may still be inspected. There is no Selenium, Playwright, browser automation, CAPTCHA solving, or hard-coded CCAC seed fallback.

## Workflow

`backend/workflow.py` builds an `AgenticPDFWorkflow` `StateGraph`. One workflow run follows these stages:

1. Crawl the supplied URL with bounded same-domain BFS.
2. Discover PDF candidates and validate links.
3. Check normalized URLs against SQLite and reuse previously completed summaries.
4. Download new PDFs and validate their response and `%PDF-` signature.
5. Extract selectable text with PyMuPDF.
6. Summarize text with BART; long inputs can be chunked hierarchically.
7. Store extracted source text, document status, summary, checksums, timestamps, and timing data.
8. Finalize run state and expose its stages/events to the UI.

Failures are tracked per document so one invalid or unsupported PDF does not prevent other discovered PDFs from being processed.

`POST /crawl` is preview-only: it discovers and validates candidate links without downloading or summarizing. `POST /process/async` starts the full workflow and returns a run ID for polling.

## Evaluation behavior

`GET /evaluation` automatically computes current operational, quality, and timing metrics from SQLite via `build_auto_evaluation_inputs()` and `build_live_evaluation_snapshot()`. `POST /evaluation/auto` evaluates all completed SQLite PDFs against human reference drafts (or editable overrides) and persists the snapshot to `evaluation_reports`. `backend/evaluation.py` uses SacreBLEU (`13a` tokenizer) for per-document BLEU-1/BLEU-4 and corpus BLEU-4, `rouge-score` for ROUGE-L precision/recall/F1, and `backend/comparison.py` (`sentence-transformers/all-MiniLM-L6-v2`) for semantic cosine similarity. `GET /documents/{doc_id}/summary` exports any document's structured summary as a `.txt` download via `backend/summary_exporter.py`. Three CCAC test pages (`/content/...`, `...-part1` with 6 docs, `...-part2` with 5 docs overlapping on TGD6) are served by `backend/main.py` and `scripts/serve_local_ccac_mirror.py`.

- **PDF Detection Rate**: Compares registry URLs against the expected CCAC PDF inventory (when CCAC documents are present) or discovered registry links.
- **Download Success Rate**: Reports successful downloads (`Success` / `Previously downloaded`) against valid PDF candidates.
- **BLEU / ROUGE-L**: Scores each completed summary's `Overview` against a source-grounded extractive reference built from the document's `extracted_text`.
- **Processing times**: Includes download, extraction, summarization, total per document, per page, fresh workflow, and reuse averages from SQLite.

## Project layout

```text
backend/
  comparison.py      Local all-MiniLM-L6-v2 semantic similarity comparison
  config.py          Runtime settings and environment loading
  crawler.py         HTTPX dynamic BFS, link scoring, sitemap handling, block reporting
  database.py        SQLite schema and persistence
  downloader.py      Safe HTTP PDF download and signature validation
  evaluation.py      Reference-based SacreBLEU, ROUGE-L, semantic & operational metrics
  extractor.py       PyMuPDF extraction and input-size checks
  main.py            FastAPI application and endpoints
  schemas.py         Pydantic API models
  summarizer.py      Hosted/local BART summarization
  summary_exporter.py Downloadable .txt summary formatter
  url_utils.py       URL normalization, scope checks, and SSRF guards
  workflow.py        LangGraph workflow
frontend/src/
  api.ts             Typed API client
  App.tsx            Navigation and application state
  components/        Shared layout, status, and summary components
  pages/             Submit, workflow, results, and evaluation views
tests/
  conftest.py
  test_core_components.py
  test_workflow_and_api.py
scripts/
  serve_local_ccac_mirror.py   Optional local CCAC demo data/server
ccac_mirror/                    Optional local CCAC demo pages and PDFs
data/                           Local SQLite database (runtime)
downloads/                      Downloaded and uploaded PDFs (runtime)
```

The local CCAC mirror remains optional demo data; the Submit URL page starts with no preset target. The predefined CCAC reference-summary benchmark has been removed.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Service and SQLite status |
| `POST` | `/crawl` | Bounded crawl preview |
| `POST` | `/process` / `/process/async` | Run PDF processing synchronously or in background |
| `GET` | `/runs` / `/runs/{run_id}` | List runs and inspect workflow state |
| `GET` | `/documents` / `/documents/{doc_id}` | List or inspect saved document records |
| `GET` | `/documents/{doc_id}/file` | Serve a locally stored PDF |
| `POST` | `/manual/pdf-url` | Process one directly supplied PDF URL |
| `POST` | `/manual/upload` | Process one uploaded PDF |
| `GET` | `/evaluation` | Read current evaluation snapshot |
| `POST` | `/evaluation/compute` | Calculate operational and reference-based summary metrics |

## Setup and verification

Install backend dependencies in a virtual environment using `requirements.txt`. Copy `.env.example` to `.env`, configure a Hugging Face token when using hosted summarization, and launch the app:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Build the frontend from `frontend` with `npm install` and `npm run build`. The development server is `npm run dev`.

Run backend tests from the project root:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Runtime configuration

See `.env.example` for the supported settings. Key options include `HF_TOKEN`, `HF_BART_MODEL`, `DATABASE_PATH`, `DOWNLOADS_DIR`, `DEFAULT_MAX_DEPTH`, `DEFAULT_MAX_PAGES`, `CRAWL_DELAY_SECONDS`, `REQUEST_TIMEOUT_SECONDS`, `MAX_RETRIES`, `MAX_PDF_BYTES`, `BART_MAX_INPUT_TOKENS`, `SUMMARIZE_LONG_PDFS`, `ENABLE_LOCAL_BART_FALLBACK`, and `ALLOW_PRIVATE_URLS`.

For faster general use, keep BFS limits to the necessary scope, prefer hosted inference with a model suited to available quota, and rely on SQLite duplicate reuse for repeat visits. Local CPU fallback and long-document chunking can add substantial latency. Crawl/download concurrency is a potential future optimization; it is not currently enabled.

Keep private URLs disabled unless explicitly needed for trusted local content. URL validation, redirect validation, and local-file path checks are part of the security boundary and should be covered when changing fetch/storage behavior.
