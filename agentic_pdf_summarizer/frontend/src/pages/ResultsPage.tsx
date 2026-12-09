import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import { SummaryModal } from "../components/SummaryModal";
import type { DocumentResultItem, DocumentsListResponse, PageKey, WorkflowRun } from "../types";

interface ResultsPageProps {
  activeRunId: string | null;
  refreshSignal: number;
  onNavigate: (page: PageKey) => void;
}

export function ResultsPage({ activeRunId, refreshSignal, onNavigate }: ResultsPageProps) {
  const [registryData, setRegistryData] = useState<DocumentsListResponse | null>(null);
  const [latestRun, setLatestRun] = useState<WorkflowRun | null>(null);
  const [viewMode, setViewMode] = useState<"run" | "registry">("registry");
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [selectedDoc, setSelectedDoc] = useState<DocumentResultItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchData = async () => {
    setLoading(true);
    setError(null);
    try {
      const docsRes = await api.getDocuments();
      setRegistryData(docsRes);

      if (activeRunId) {
        try {
          const runRes = await api.getRun(activeRunId);
          setLatestRun(runRes);
          if (runRes.documents && runRes.documents.length > 0) {
            setViewMode("run");
          }
        } catch {
          setLatestRun(null);
        }
      } else {
        const runsRes = await api.listRuns();
        if (runsRes.runs.length > 0) {
          setLatestRun(runsRes.runs[0]);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load documents from API.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchData();
  }, [activeRunId, refreshSignal]);

  const handleResetRegistry = async () => {
    if (!window.confirm("Clear all SQLite document records, workflow logs, evaluations, and downloaded PDFs?")) {
      return;
    }
    setResetting(true);
    setError(null);
    try {
      await api.resetRegistry();
      setLatestRun(null);
      setViewMode("registry");
      await fetchData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset SQLite registry.");
    } finally {
      setResetting(false);
    }
  };

  const activeDocuments: DocumentResultItem[] = useMemo(() => {
    if (viewMode === "run" && latestRun?.documents) {
      return latestRun.documents;
    }
    return registryData?.documents || [];
  }, [viewMode, latestRun, registryData]);

  const filteredDocuments = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return activeDocuments.filter((doc) => {
      const url = (doc.source_url || doc.pdf_url || "").toLowerCase();
      const matchesSearch =
        !q ||
        doc.document_name.toLowerCase().includes(q) ||
        url.includes(q) ||
        (doc.source_page_url || "").toLowerCase().includes(q);
      const matchesStatus =
        statusFilter === "ALL" ||
        doc.processing_status.toLowerCase().includes(statusFilter.toLowerCase());
      return matchesSearch && matchesStatus;
    });
  }, [activeDocuments, searchQuery, statusFilter]);

  const kpis = useMemo(() => {
    if (viewMode === "run" && latestRun?.overview) {
      const ov = latestRun.overview;
      return [
        { label: "Total PDFs Discovered", value: ov.total_pdfs_found },
        { label: "Valid PDFs", value: ov.valid_pdfs },
        { label: "Newly Downloaded", value: ov.new_pdfs_downloaded },
        { label: "Previously Reused", value: ov.previous_pdfs_reused },
        { label: "Successfully Processed", value: ov.successfully_processed_pdfs },
        { label: "Failed / Skipped", value: ov.failed_pdfs },
      ];
    }

    const docs = registryData?.documents || [];
    const stats = registryData?.stats;
    const validCount = docs.filter(
      (d) => d.download_status === "Success" || d.download_status === "Previously downloaded"
    ).length;
    return [
      { label: "Total PDFs in Registry", value: stats?.total ?? docs.length },
      { label: "Valid PDFs", value: validCount },
      { label: "Downloaded Files", value: stats?.downloaded ?? 0 },
      { label: "Reused (Latest Run)", value: latestRun?.overview?.previous_pdfs_reused ?? 0 },
      { label: "Completed Summaries", value: stats?.completed ?? 0 },
      { label: "Failed / Excluded", value: stats?.failed ?? 0 },
    ];
  }, [viewMode, latestRun, registryData]);

  return (
    <div className="space-y-6">
      {/* Header & View Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">
            Results &amp; Document Registry
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Real SQLite document records, download validations, timestamps, and structured BART
            summaries.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {latestRun && (
            <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 shadow-2xs">
              <button
                type="button"
                onClick={() => setViewMode("run")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  viewMode === "run"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                Latest Run ({latestRun.documents.length})
              </button>
              <button
                type="button"
                onClick={() => setViewMode("registry")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  viewMode === "registry"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                Full SQLite Registry ({registryData?.total ?? 0})
              </button>
            </div>
          )}

          <button
            type="button"
            disabled={resetting}
            onClick={() => void handleResetRegistry()}
            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700 shadow-2xs hover:bg-rose-100 disabled:opacity-60"
          >
            {resetting ? "Resetting..." : "Reset Registry"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <span>{error}</span>
        </div>
      )}

      {/* 6 KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {kpis.map((kpi) => (
          <div
            key={kpi.label}
            className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs"
          >
            <span className="text-xs font-medium text-slate-500">{kpi.label}</span>
            <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums">
              {loading && !registryData ? "—" : kpi.value}
            </p>
          </div>
        ))}
      </div>

      {/* Empty State */}
      {!loading && activeDocuments.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center shadow-2xs">
          <h2 className="text-base font-semibold text-slate-900">
            {viewMode === "run" && latestRun?.status === "Blocked"
              ? "Target Website Blocked Automated Crawling (BLOCKED_403)"
              : "No PDF Documents Recorded Yet"}
          </h2>
          <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
            {viewMode === "run" && latestRun?.status === "Blocked"
              ? latestRun.error_message ||
                "The target website blocked automated crawling with an anti-bot challenge. Use the CCAC Local Site or Manual PDF Input."
              : "Submit a website URL to crawl for PDFs, download validated files, and generate summaries stored in SQLite."}
          </p>
          <button
            type="button"
            onClick={() => onNavigate("submit")}
            className="mt-5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            Submit Website URL
          </button>
        </div>
      ) : (
        /* Filter Bar & Document Table */
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3.5">
            <div className="w-full max-w-xs">
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter by filename or URL..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:outline-none"
              />
            </div>

            <div className="flex items-center gap-2">
              <label htmlFor="status-filter" className="text-xs font-medium text-slate-500">
                Status:
              </label>
              <select
                id="status-filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-indigo-600 focus:outline-none"
              >
                <option value="ALL">All Statuses</option>
                <option value="Completed">Completed</option>
                <option value="Reused">Reused Existing Summary</option>
                <option value="Skipped">Skipped (Scanned / Over-limit)</option>
                <option value="Failed">Failed</option>
                <option value="Invalid">Invalid PDF</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50/70 text-slate-500">
                <tr>
                  <th className="px-5 py-3 font-medium">Document Name</th>
                  <th className="px-4 py-3 font-medium">Source URL</th>
                  <th className="px-4 py-3 font-medium">Download Status</th>
                  <th className="px-4 py-3 font-medium">Processing Status</th>
                  <th className="px-4 py-3 font-medium">History Timestamps</th>
                  <th className="px-5 py-3 text-right font-medium">Summary</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredDocuments.map((doc, idx) => {
                  const sourceUrl = doc.source_url || doc.pdf_url || "";
                  const isHttpSource = /^https?:\/\//i.test(sourceUrl);
                  return (
                    <tr key={sourceUrl || idx} className="hover:bg-slate-50/60">
                      <td className="px-5 py-3.5">
                        <p className="font-medium text-slate-900">{doc.document_name}</p>
                        {doc.page_count != null && (
                          <p className="mt-0.5 text-[11px] text-slate-500 tabular-nums">
                            {doc.page_count} page{doc.page_count === 1 ? "" : "s"}
                          </p>
                        )}
                        {doc.error_message && (
                          <p className="mt-1 max-w-xs text-[11px] text-rose-600">
                            {doc.error_message}
                          </p>
                        )}
                      </td>
                      <td className="max-w-xs px-4 py-3.5">
                        {isHttpSource ? (
                          <a
                            href={sourceUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="block max-w-full truncate text-indigo-600 hover:underline"
                          >
                            {sourceUrl}
                          </a>
                        ) : (
                          <span className="inline-flex items-center rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                            Uploaded PDF (SHA-256 deduplicated)
                          </span>
                        )}
                        {doc.source_page_url && (
                          <p className="mt-0.5 truncate text-[11px] text-slate-400">
                            Found on: {doc.source_page_url}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3.5">
                        <StatusBadge status={doc.download_status} />
                      </td>
                      <td className="px-4 py-3.5">
                        <StatusBadge status={doc.processing_status} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 text-[11px] text-slate-600 tabular-nums">
                        <div>
                          <span className="font-medium text-slate-500">First seen:</span>{" "}
                          {doc.first_seen_at ? new Date(doc.first_seen_at).toLocaleString() : "—"}
                        </div>
                        <div>
                          <span className="font-medium text-slate-500">Last seen:</span>{" "}
                          {doc.last_seen_at ? new Date(doc.last_seen_at).toLocaleString() : "—"}
                        </div>
                        <div>
                          <span className="font-medium text-slate-500">Processed:</span>{" "}
                          {doc.processed_at ? new Date(doc.processed_at).toLocaleString() : "—"}
                        </div>
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex items-center justify-end gap-2">
                          {doc.id != null && doc.summary && (
                            <a
                              href={`/documents/${doc.id}/summary`}
                              download
                              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
                            >
                              Download Summary
                            </a>
                          )}
                          <button
                            type="button"
                            onClick={() => setSelectedDoc(doc)}
                            className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                              doc.summary
                                ? "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                            }`}
                          >
                            {doc.summary ? "View Summary" : "Inspect"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <SummaryModal doc={selectedDoc} onClose={() => setSelectedDoc(null)} />
    </div>
  );
}
