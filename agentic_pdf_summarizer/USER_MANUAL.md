# DocSum User Manual

DocSum crawls a website for PDF links, checks for duplicates, downloads valid PDFs, extracts selectable text, and produces structured BART summaries. The interface is served by FastAPI and stores records in a local SQLite database.

## Requirements

- Python 3.11 or newer
- Node.js 18+ and npm only when building or running the frontend separately
- A Hugging Face token for hosted BART summarization

## Install and run

From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `HF_TOKEN` for hosted BART summarization in `.env`. Never paste the token into chat or commit it. To build the web interface:

```powershell
cd frontend
npm install
npm run build
cd ..
```

Start the application from the project directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. For frontend development with Vite, run the backend in one terminal and `npm run dev` from `frontend` in another; open `http://localhost:5173/`.

The Submit URL form starts empty: enter a public `http://` or `https://` website URL. Crawl depth and page limits bound how much of the site is visited.

## Process a website

- **Start Crawl** calls `POST /crawl` and previews PDF links found by dynamic priority-guided same-domain BFS (default depth `1`, max `15` pages, adaptive priority enabled). It does not download PDFs or generate summaries.
- **Process PDFs** starts the complete workflow: crawl, discover and validate PDFs, check the SQLite registry, download new PDFs, extract text, generate summaries, and save results.
- **Manual PDF Input (Fallback for Protected Websites)** at the bottom of Submit URL lets you process a direct PDF URL (`POST /manual/pdf-url`) or upload a local PDF file (`POST /manual/upload`) through the same validation, SHA-256 deduplication, PyMuPDF extraction, and BART summarization pipeline.
- **Workflow** shows the run stages, status, events, and recent runs. The page polls while a run is active.
- **Results & Registry** shows summaries for the latest run or saved documents, with **View Summary** and **Download Summary** (`.txt`) actions per document.

### Built-in CCAC Test Pages (Duplicate Verification)
1. `/content/oil-and-gas-methane-partnership-technical-guidance-documents` — all 10 documents
2. `/content/oil-and-gas-methane-partnership-technical-guidance-documents-part1` — first 6 documents (TGD1–TGD6)
3. `/content/oil-and-gas-methane-partnership-technical-guidance-documents-part2` — 5 documents (TGD6–TGD9 & Appendix A; overlaps on TGD6 to verify SQLite duplicate detection)

## Evaluation

Opening **Evaluation** automatically computes and displays the mandatory metrics and processing times from SQLite (`GET /evaluation`):

1. **1. PDF Detection Rate**: Automatically evaluates detected PDF links against the CCAC inventory (or discovered registry links).
2. **2. Download Success Rate**: Computed live from SQLite download outcomes (`Saved Valid PDFs / Valid Detected × 100`).
3. **3. SacreBLEU Score**: Corpus BLEU-4 and per-document BLEU-1 / BLEU-4 (`13a` tokenizer) scored against human reference drafts.
4. **4. ROUGE-L (F1)**: Aggregate and per-document ROUGE-L F1, Precision, and Recall (`0–100` scale).
5. **5. Semantic Similarity (`all-MiniLM-L6-v2`)**: Embedding cosine similarity comparing BART summaries against human references.
6. **Per-Document BLEU & ROUGE-L Breakdown**: Table displaying `BLEU-1`, `BLEU-4`, `ROUGE-L F1`, `Precision`, `Recall`, and `Semantic Sim (MiniLM)` for each selected PDF.
7. **Processing Time**: Live SQLite averages for download, extraction, summarization, total-per-document, per-page, fresh workflow, and repeat-run reuse timings.

Click **Save Evaluation Snapshot** (`POST /evaluation/auto`) to persist the current evaluation report to SQLite.

## Configuration and data

Common `.env` settings:

| Variable | Purpose |
|---|---|
| `HF_TOKEN` | Hugging Face Inference API token |
| `HF_BART_MODEL` | Model identifier; defaults to `facebook/bart-large-cnn` |
| `DATABASE_PATH` | SQLite registry file |
| `DOWNLOADS_DIR` | Location for downloaded and uploaded PDFs |
| `DEFAULT_MAX_DEPTH` / `DEFAULT_MAX_PAGES` | Default BFS bounds |
| `REQUEST_TIMEOUT_SECONDS` / `MAX_RETRIES` | HTTP request behavior |
| `MAX_PDF_BYTES` | Maximum accepted PDF size |
| `BART_MAX_INPUT_TOKENS` | Per-chunk BART input limit |
| `SUMMARIZE_LONG_PDFS` | Enable hierarchical summarization for long PDFs |
| `ENABLE_LOCAL_BART_FALLBACK` | Allow local BART inference when hosted inference is unavailable |
| `ALLOW_PRIVATE_URLS` | Allow loopback/private URLs; keep disabled unless using trusted local content |

SQLite data is stored at `data/pdf_registry.db` by default, and PDF files are stored under `downloads/`. Keep `.env` private and do not expose the API to untrusted networks without deployment hardening.

## Troubleshooting

- **HTTP 403 / blocked crawl**: Use a site that permits automated access, an authorized direct PDF URL, or upload a locally obtained PDF.
- **HF token error**: Configure `HF_TOKEN`, or use the optional local model fallback with the required model dependencies and model files.
- **No usable text**: Image-only/scanned PDFs are not OCR-processed.
- **Long input rejected**: Enable `SUMMARIZE_LONG_PDFS=true` to use hierarchical chunking.
- **BLEU/ROUGE unavailable**: Load summaries and enter independent human-written reference summaries. Empty references are excluded from these scores.

### Improving run time

- Lower `DEFAULT_MAX_DEPTH` and `DEFAULT_MAX_PAGES` to constrain the crawl to the necessary part of a site; adjust `CRAWL_DELAY_SECONDS` only while respecting the target site's access policy.
- Repeat crawls can reuse completed SQLite summaries instead of downloading and summarizing duplicate PDFs.
- Hosted summarization avoids downloading and initializing a large local model, but shared inference providers may queue or throttle requests. Select a smaller compatible model with `HF_BART_MODEL` if it is available to your Hugging Face account.
- Local BART fallback may be especially slow on CPU. Set `ENABLE_LOCAL_BART_FALLBACK=false` if you prefer a clear hosted-inference failure over a long local fallback.
- Hierarchical summarization makes multiple model requests for long PDFs. Disable it if processing time matters more than handling long documents; such documents will be skipped when they exceed the configured input limit.

Run the automated tests from the project directory:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
