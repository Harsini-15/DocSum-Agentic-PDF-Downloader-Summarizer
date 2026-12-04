import { useState } from "react";
import { api } from "../api";
import type { CrawlResponse, HealthResponse } from "../types";

interface HomePageProps {
  health: HealthResponse | null;
  onWorkflowStarted: (runId: string) => void;
}

function validateClientUrl(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return "Please enter a URL before starting.";
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return "Enter a complete URL including http:// or https://.";
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return "Only http:// and https:// URLs are supported (schemes such as file:// are rejected).";
  }
  const host = parsed.hostname.toLowerCase();
  if (host === "0.0.0.0" || host === "169.254.169.254") {
    return "Internal cloud metadata and wildcard addresses are blocked for security.";
  }
  return null;
}

export function HomePage({ health, onWorkflowStarted }: HomePageProps) {
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [maxDepth, setMaxDepth] = useState(1);
  const [maxPages, setMaxPages] = useState(15);

  const [validationError, setValidationError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isCrawlingOnly, setIsCrawlingOnly] = useState(false);
  const [crawlPreview, setCrawlPreview] = useState<CrawlResponse | null>(null);

  // Manual PDF input fallback states
  const [manualPdfUrl, setManualPdfUrl] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [manualError, setManualError] = useState<string | null>(null);
  const [isProcessingManualUrl, setIsProcessingManualUrl] = useState(false);
  const [isUploadingPdf, setIsUploadingPdf] = useState(false);

  const handleStartWorkflow = async (e: React.FormEvent) => {
    e.preventDefault();
    const err = validateClientUrl(websiteUrl);
    if (err) {
      setValidationError(err);
      return;
    }
    setValidationError(null);
    setServerError(null);
    setIsProcessing(true);
    try {
      const res = await api.startProcessAsync({
        website_url: websiteUrl.trim(),
        max_depth: maxDepth,
        max_pages: maxPages,
      });
      onWorkflowStarted(res.run_id);
    } catch (error) {
      setServerError(error instanceof Error ? error.message : "Failed to start workflow.");
    } finally {
      setIsProcessing(false);
    }
  };

  const handleCrawlOnly = async () => {
    const err = validateClientUrl(websiteUrl);
    if (err) {
      setValidationError(err);
      return;
    }
    setValidationError(null);
    setServerError(null);
    setIsCrawlingOnly(true);
    setCrawlPreview(null);
    try {
      const res = await api.crawlWebsite({
        website_url: websiteUrl.trim(),
        max_depth: maxDepth,
        max_pages: maxPages,
      });
      setCrawlPreview(res);
    } catch (error) {
      setServerError(error instanceof Error ? error.message : "Crawl request failed.");
    } finally {
      setIsCrawlingOnly(false);
    }
  };

  const handleManualPdfUrlSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const err = validateClientUrl(manualPdfUrl);
    if (err) {
      setManualError(err);
      return;
    }
    setManualError(null);
    setIsProcessingManualUrl(true);
    try {
      const res = await api.processManualUrl({
        pdf_url: manualPdfUrl.trim(),
      });
      onWorkflowStarted(res.run_id);
    } catch (error) {
      setManualError(error instanceof Error ? error.message : "Failed to process PDF URL.");
    } finally {
      setIsProcessingManualUrl(false);
    }
  };

  const handleManualUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) {
      setManualError("Please select a .pdf file to upload.");
      return;
    }
    setManualError(null);
    setIsUploadingPdf(true);
    try {
      const res = await api.uploadManualPdf(selectedFile);
      onWorkflowStarted(res.run_id);
    } catch (error) {
      setManualError(error instanceof Error ? error.message : "Failed to upload and process PDF.");
    } finally {
      setIsUploadingPdf(false);
    }
  };

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-3xl">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900 sm:text-3xl">
            DocSum — Agentic PDF Downloader &amp; Summarizer
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-slate-600">
            Automatically crawl website links using Breadth-First Search (BFS), prevent repeated
            downloads with SQLite duplicate detection, extract text via PyMuPDF, and generate
            clear structured summaries with BART.
          </p>
        </div>

      </div>

      {/* Main Submission Grid */}
      <div className="grid gap-6 lg:grid-cols-3">
        {/* Website Crawler Form Card */}
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-2xs lg:col-span-2">
          <form onSubmit={handleStartWorkflow} className="space-y-5" noValidate>
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label
                  htmlFor="website-url-input"
                  className="block text-sm font-medium text-slate-900"
                >
                  Target Website URL
                </label>
              </div>

              <div className="mt-2">
                <input
                  id="website-url-input"
                  type="url"
                  value={websiteUrl}
                  onChange={(e) => {
                    setWebsiteUrl(e.target.value);
                    if (validationError) setValidationError(null);
                  }}
                  placeholder="https://example.org/technical-documents"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 shadow-2xs placeholder:text-slate-400 focus:border-indigo-600 focus:ring-2 focus:ring-indigo-600/15 focus:outline-none"
                />
              </div>

              {validationError && (
                <p className="mt-2 text-xs font-medium text-rose-600">
                  {validationError}
                </p>
              )}
            </div>

            {/* Crawl Bounds */}
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="max-depth-input"
                  className="block text-xs font-medium text-slate-700"
                >
                  Max BFS Crawl Depth (0–4)
                </label>
                <input
                  id="max-depth-input"
                  type="number"
                  min={0}
                  max={4}
                  value={maxDepth}
                  onChange={(e) => setMaxDepth(Number(e.target.value))}
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 tabular-nums focus:border-indigo-600 focus:ring-2 focus:ring-indigo-600/15 focus:outline-none"
                />
              </div>
              <div>
                <label
                  htmlFor="max-pages-input"
                  className="block text-xs font-medium text-slate-700"
                >
                  Max Pages Visited (1–100)
                </label>
                <input
                  id="max-pages-input"
                  type="number"
                  min={1}
                  max={100}
                  value={maxPages}
                  onChange={(e) => setMaxPages(Number(e.target.value))}
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 tabular-nums focus:border-indigo-600 focus:ring-2 focus:ring-indigo-600/15 focus:outline-none"
                />
              </div>
            </div>

            {serverError && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-800">
                <p className="font-medium">Workflow Request Error</p>
                <p className="mt-0.5 text-xs text-rose-700">{serverError}</p>
              </div>
            )}

            {/* Actions */}
            <div className="space-y-2.5 pt-1">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="submit"
                  disabled={isProcessing || isCrawlingOnly}
                  className="inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white shadow-2xs transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
                >
                  <span>{isProcessing ? "Starting Workflow..." : "Process PDFs"}</span>
                </button>

                <button
                  type="button"
                  onClick={handleCrawlOnly}
                  disabled={isProcessing || isCrawlingOnly}
                  className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
                >
                  <span>{isCrawlingOnly ? "Crawling..." : "Start Crawl"}</span>
                </button>
              </div>
            </div>
          </form>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
            <h2 className="text-sm font-semibold text-slate-900">System Status</h2>
            <dl className="mt-3 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <dt className="text-slate-600">SQLite Registry</dt>
                <dd className="font-medium text-emerald-700">
                  {health?.database_connected ? "Connected" : "Checking..."}
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-slate-600">BART Model</dt>
                <dd className="font-mono text-[11px] text-slate-800">
                  {health?.bart_model || "facebook/bart-large-cnn"}
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-slate-600">Stored Documents</dt>
                <dd className="font-medium text-slate-800 tabular-nums">
                  {health?.total_documents_in_registry ?? 0}
                </dd>
              </div>
            </dl>
        </div>
      </div>

      {/* Start Crawl Preview */}
      {crawlPreview && (
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                BFS Crawl Preview (
                <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-700">
                  POST /crawl
                </code>
                )
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Accessible pages crawled: {crawlPreview.pages_crawled} · Blocked pages:{" "}
                {crawlPreview.blocked_pages?.length ?? 0} · Candidate links checked:{" "}
                {crawlPreview.candidate_links_checked} · Time:{" "}
                {crawlPreview.crawl_time_sec.toFixed(2)}s.
              </p>
            </div>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 tabular-nums">
              {crawlPreview.total_pdfs_found} PDF candidate(s)
            </span>
          </div>

          {crawlPreview.blocked_by_protection && (
            <div className="mt-4 rounded-lg border border-orange-200 bg-orange-50 p-3.5 text-xs text-orange-950">
              <p className="font-semibold">
                BLOCKED_403: Target website blocked automated crawling
              </p>
              <p className="mt-0.5">
                {crawlPreview.errors[crawlPreview.errors.length - 1]?.message ||
                  crawlPreview.errors[0]?.message ||
                  "HTTP 403 / Cloudflare challenge encountered."}
              </p>
              <p className="mt-1 text-orange-800">
                Use the <strong>Manual PDF Input</strong> fallback below to process an approved
                direct PDF URL or upload a local PDF file through the exact same pipeline.
              </p>
            </div>
          )}

          {crawlPreview.discovered_pdfs.length > 0 ? (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-4 font-medium">Document Name</th>
                    <th className="py-2 pr-4 font-medium">PDF URL</th>
                    <th className="py-2 pr-4 font-medium">Method</th>
                    <th className="py-2 font-medium">Source Page</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {crawlPreview.discovered_pdfs.map((pdf) => (
                    <tr key={pdf.pdf_url}>
                      <td className="py-2.5 pr-4 font-medium text-slate-900">
                        {pdf.document_name}
                      </td>
                      <td className="max-w-xs truncate py-2.5 pr-4">
                        <a
                          href={pdf.pdf_url}
                          target="_blank"
                          rel="noreferrer"
                          className="block truncate text-indigo-600 hover:underline"
                        >
                          {pdf.pdf_url}
                        </a>
                      </td>
                      <td className="py-2.5 pr-4 text-slate-600">{pdf.discovery_method}</td>
                      <td className="max-w-xs truncate py-2.5 text-slate-500">
                        {pdf.source_page_url}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            !crawlPreview.blocked_by_protection && (
              <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600">
                Crawl completed with 0 PDF links discovered within the configured bounds.
              </div>
            )
          )}

          {crawlPreview.errors.length > 0 && !crawlPreview.blocked_by_protection && (
            <div className="mt-4 space-y-1.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
              <p className="font-medium text-slate-800">Crawl Notices ({crawlPreview.errors.length})</p>
              {crawlPreview.errors.map((err, idx) => (
                <p key={idx}>
                  <span className="font-medium">{err.error_type}:</span> {err.message}
                </p>
              ))}
            </div>
          )}

          <div className="mt-4 flex justify-end">
            <button
              type="button"
              onClick={handleStartWorkflow}
              className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-700"
            >
              Process Discovered PDFs
            </button>
          </div>
        </div>
      )}

      {/* Manual PDF Input Fallback Section (URL + File Upload) */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-2xs">
        <div className="max-w-3xl">
          <h2 className="text-base font-semibold text-slate-900">
            Manual PDF Input (Fallback for Protected Websites)
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            If a target website blocks automated crawling (e.g., Cloudflare HTTP 403), you can
            provide an individual PDF URL or upload a local PDF file. Both options run through the
            same PDF signature validation, SQLite duplicate check, PyMuPDF extraction, and BART
            summarization pipeline.
          </p>
        </div>

        {manualError && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            <span>{manualError}</span>
          </div>
        )}

        <div className="mt-5 grid gap-6 md:grid-cols-2">
          {/* Option 1: Direct PDF URL */}
          <form
            onSubmit={handleManualPdfUrlSubmit}
            className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/60 p-4"
            noValidate
          >
            <label
              htmlFor="manual-pdf-url-input"
              className="block text-xs font-semibold text-slate-800"
            >
              Enter Individual PDF URL
            </label>
            <input
              id="manual-pdf-url-input"
              type="url"
              value={manualPdfUrl}
              onChange={(e) => {
                setManualPdfUrl(e.target.value);
                if (manualError) setManualError(null);
              }}
              placeholder="https://example.org/guidance-document.pdf"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:outline-none"
            />
            <button
              type="submit"
              disabled={isProcessingManualUrl || isUploadingPdf}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-slate-800 disabled:opacity-60"
            >
              {isProcessingManualUrl ? "Processing PDF URL..." : "Process PDF URL"}
            </button>
            <p className="text-[11px] text-slate-500">
              Downloads and validates a single public PDF URL via{" "}
              <code className="rounded bg-slate-200/70 px-1 py-0.5 font-mono">POST /manual/pdf-url</code>.
            </p>
          </form>

          {/* Option 2: Upload Local PDF */}
          <form
            onSubmit={handleManualUploadSubmit}
            className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/60 p-4"
          >
            <label
              htmlFor="manual-pdf-file-input"
              className="block text-xs font-semibold text-slate-800"
            >
              Upload PDF File
            </label>
            <input
              id="manual-pdf-file-input"
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => {
                setSelectedFile(e.target.files?.[0] ?? null);
                if (manualError) setManualError(null);
              }}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-indigo-50 file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-indigo-700 hover:file:bg-indigo-100"
            />
            <button
              type="submit"
              disabled={isUploadingPdf || isProcessingManualUrl}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-slate-800 disabled:opacity-60"
            >
              {isUploadingPdf ? "Uploading & Processing..." : "Upload & Process PDF"}
            </button>
            <p className="text-[11px] text-slate-500">
              Validates the <code className="rounded bg-slate-200/70 px-1 py-0.5 font-mono">%PDF-</code>{" "}
              signature, deduplicates by SHA-256 in SQLite, extracts text, and summarizes via{" "}
              <code className="rounded bg-slate-200/70 px-1 py-0.5 font-mono">POST /manual/upload</code>.
            </p>
          </form>
        </div>
      </section>
    </div>
  );
}
