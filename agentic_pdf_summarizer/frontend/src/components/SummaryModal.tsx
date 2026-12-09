import { useEffect, useState } from "react";
import { StatusBadge } from "./StatusBadge";
import type { DocumentResultItem } from "../types";

interface SummaryModalProps {
  doc: DocumentResultItem | null;
  onClose: () => void;
}

interface ParsedSummary {
  title: string;
  overview: string;
  keyPoints: string[];
  technicalDetails: string[];
  conclusion: string;
  raw: string;
}

function parseStructuredSummary(raw: string, fallbackName: string): ParsedSummary {
  const sections: Record<string, string[]> = {};
  let currentKey = "body";
  sections[currentKey] = [];

  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (trimmed.startsWith("Document title:")) {
      sections["title"] = [trimmed.replace("Document title:", "").trim()];
      currentKey = "title";
    } else if (trimmed === "Overview:" || trimmed.startsWith("Overview:")) {
      const rest = trimmed.replace("Overview:", "").trim();
      sections["overview"] = rest ? [rest] : [];
      currentKey = "overview";
    } else if (trimmed === "Key points:" || trimmed.startsWith("Key points:")) {
      sections["key_points"] = [];
      currentKey = "key_points";
    } else if (
      trimmed === "Important technical details:" ||
      trimmed.startsWith("Important technical details:")
    ) {
      sections["technical_details"] = [];
      currentKey = "technical_details";
    } else if (trimmed === "Conclusion:" || trimmed.startsWith("Conclusion:")) {
      const rest = trimmed.replace("Conclusion:", "").trim();
      sections["conclusion"] = rest ? [rest] : [];
      currentKey = "conclusion";
    } else if (trimmed) {
      sections[currentKey] = sections[currentKey] || [];
      sections[currentKey].push(trimmed);
    }
  }

  const stripBullets = (lines: string[] = []) =>
    lines.map((l) => l.replace(/^[-•*]\s+/, "").trim()).filter(Boolean);

  return {
    title: (sections["title"] || []).join(" ") || fallbackName,
    overview: (sections["overview"] || []).join(" "),
    keyPoints: stripBullets(sections["key_points"]),
    technicalDetails: stripBullets(sections["technical_details"]),
    conclusion: (sections["conclusion"] || []).join(" "),
    raw,
  };
}

export function SummaryModal({ doc, onClose }: SummaryModalProps) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!doc) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [doc, onClose]);

  if (!doc) return null;

  const sourceUrl = doc.source_url || doc.pdf_url || "";
  const parsed = doc.summary ? parseStructuredSummary(doc.summary, doc.document_name) : null;

  const handleCopy = async () => {
    if (!doc.summary) return;
    try {
      await navigator.clipboard.writeText(doc.summary);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable in non-secure contexts
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="summary-modal-title"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 bg-slate-50/70 px-6 py-4">
          <div className="min-w-0">
            <div className="text-xs font-medium text-indigo-600">
              <span>Document Summary</span>
            </div>
            <h2
              id="summary-modal-title"
              className="mt-1 truncate text-lg font-semibold text-slate-900"
            >
              {parsed?.title || doc.document_name}
            </h2>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <StatusBadge status={doc.download_status} />
              <StatusBadge status={doc.processing_status} />
              {doc.page_count != null && (
                <span className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-xs font-medium text-slate-600 tabular-nums">
                  {doc.page_count} page{doc.page_count === 1 ? "" : "s"}
                </span>
              )}
              {doc.processing_time_sec != null && (
                <span className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-xs font-medium text-slate-600 tabular-nums">
                  {doc.processing_time_sec.toFixed(2)}s
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close summary dialog"
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
          >
            Close
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {/* Metadata strip */}
          <div className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs sm:grid-cols-2">
            <div className="min-w-0">
              <span className="font-medium text-slate-500">Source PDF</span>
              {/^https?:\/\//i.test(sourceUrl) ? (
                <a
                  href={sourceUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-0.5 block truncate font-medium text-indigo-600 hover:underline"
                >
                  {sourceUrl}
                </a>
              ) : (
                <p className="mt-0.5 truncate font-mono text-[11px] text-slate-700">
                  Uploaded PDF ({sourceUrl})
                </p>
              )}
            </div>
            <div className="space-y-0.5 text-slate-700 tabular-nums">
              <span className="font-medium text-slate-500">Document History Timestamps</span>
              <p>First seen: {doc.first_seen_at ? new Date(doc.first_seen_at).toLocaleString() : "—"}</p>
              <p>Last seen: {doc.last_seen_at ? new Date(doc.last_seen_at).toLocaleString() : "—"}</p>
              <p>Processed: {doc.processed_at ? new Date(doc.processed_at).toLocaleString() : "—"}</p>
            </div>
          </div>

          {doc.error_message && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              <p className="font-medium">Processing Notice / Error</p>
              <p className="mt-1 text-rose-700">{doc.error_message}</p>
            </div>
          )}

          {parsed ? (
            parsed.overview || parsed.keyPoints.length > 0 ? (
              <div className="space-y-5">
                {parsed.overview && (
                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Overview
                    </h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-slate-700">
                      {parsed.overview}
                    </p>
                  </section>
                )}

                {parsed.keyPoints.length > 0 && (
                  <section>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Key Points
                    </h3>
                    <ul className="mt-2 space-y-2">
                      {parsed.keyPoints.map((pt, idx) => (
                        <li
                          key={idx}
                          className="flex items-start gap-2.5 text-sm leading-relaxed text-slate-700"
                        >
                          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-600" />
                          <span>{pt}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                {parsed.technicalDetails.length > 0 && (
                  <section className="rounded-lg border border-slate-200 bg-slate-50/60 p-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Important Technical Details
                    </h3>
                    <ul className="mt-2 space-y-1.5">
                      {parsed.technicalDetails.map((detail, idx) => (
                        <li
                          key={idx}
                          className="flex items-start gap-2 text-sm leading-relaxed text-slate-700"
                        >
                          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-400" />
                          <span>{detail}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                {parsed.conclusion && (
                  <section className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-indigo-700">
                      Conclusion
                    </h3>
                    <p className="mt-1.5 text-sm font-medium leading-relaxed text-slate-800">
                      {parsed.conclusion}
                    </p>
                  </section>
                )}
              </div>
            ) : (
              <pre className="whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-4 font-sans text-sm leading-relaxed text-slate-700">
                {parsed.raw}
              </pre>
            )
          ) : (
            <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-8 text-center text-sm text-slate-500">
              No summary was generated for this document.
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/70 px-6 py-3.5">
          <div className="flex items-center gap-2">
            {doc.id != null && doc.summary && (
              <a
                href={`/documents/${doc.id}/summary`}
                download
                className="inline-flex items-center rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 shadow-2xs transition hover:bg-indigo-100"
              >
                Download Summary
              </a>
            )}
            {doc.id != null &&
              (doc.download_status === "Success" ||
                doc.download_status === "Previously downloaded") && (
                <a
                  href={`/documents/${doc.id}/file`}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50"
                >
                  Open Local PDF
                </a>
              )}
          </div>

          <div className="flex items-center gap-2">
            {doc.summary && (
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
              >
                {copied ? "Copied" : "Copy Summary"}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-2xs transition hover:bg-indigo-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
            >
              Done
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
