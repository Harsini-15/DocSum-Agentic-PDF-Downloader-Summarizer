import { useEffect, useState } from "react";
import { api } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import type { PageKey, WorkflowRun } from "../types";

interface WorkflowPageProps {
  activeRunId: string | null;
  onSelectRun: (runId: string) => void;
  onNavigate: (page: PageKey) => void;
  onRunCompleted: () => void;
}

export function WorkflowPage({
  activeRunId,
  onSelectRun,
  onNavigate,
  onRunCompleted,
}: WorkflowPageProps) {
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [recentRuns, setRecentRuns] = useState<WorkflowRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadRunsList = async () => {
    try {
      const res = await api.listRuns();
      setRecentRuns(res.runs);
      if (!activeRunId && res.runs.length > 0) {
        onSelectRun(res.runs[0].run_id);
      }
    } catch {
      // Ignore list refresh error if backend unreachable
    }
  };

  useEffect(() => {
    void loadRunsList();
  }, []);

  useEffect(() => {
    if (!activeRunId) return;
    let cancelled = false;
    let timer: number | undefined;

    const fetchRun = async () => {
      try {
        if (!run || run.run_id !== activeRunId) {
          setLoading(true);
        }
        const data = await api.getRun(activeRunId);
        if (cancelled) return;
        setRun(data);
        setError(null);
        setLoading(false);

        if (data.status === "Running") {
          timer = window.setTimeout(fetchRun, 1000);
        } else {
          onRunCompleted();
          void loadRunsList();
        }
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load workflow state.");
        setLoading(false);
      }
    };

    void fetchRun();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [activeRunId]);

  if (!activeRunId && recentRuns.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center shadow-2xs">
        <h2 className="text-base font-semibold text-slate-900">No Workflow Runs Yet</h2>
        <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">
          Submit a website URL first to observe the 8-stage LangGraph workflow state and real-time
          backend events.
        </p>
        <button
          type="button"
          onClick={() => onNavigate("submit")}
          className="mt-5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
        >
          Go to Submit URL
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header + Recent Run Selector */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">
            LangGraph Workflow Execution
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Live backend stage transitions and event log from SQLite (
            <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-700">
              GET /runs/&#123;run_id&#125;
            </code>
            ).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {recentRuns.length > 0 && (
            <select
              aria-label="Select workflow run"
              value={activeRunId || ""}
              onChange={(e) => onSelectRun(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 focus:border-indigo-600 focus:outline-none"
            >
              {recentRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.status} · {r.website_url.slice(0, 48)} ({new Date(r.started_at).toLocaleTimeString()})
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          {error}
        </div>
      )}

      {loading && !run ? (
        <div className="flex items-center justify-center rounded-xl border border-slate-200 bg-white p-12 text-sm text-slate-500">
          Loading workflow run state...
        </div>
      ) : (
        run && (
          <>
            {/* Run Summary Header Card */}
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <StatusBadge status={run.status} />
                    <span className="font-mono text-xs text-slate-500">Run ID: {run.run_id}</span>
                  </div>
                  <p className="mt-2 truncate text-sm font-medium text-slate-900">
                    {run.website_url}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-500 tabular-nums">
                    Started: {new Date(run.started_at).toLocaleString()}
                    {run.completed_at &&
                      ` · Completed: ${new Date(run.completed_at).toLocaleString()}`}
                  </p>
                </div>

                {run.status !== "Running" && (
                  <button
                    type="button"
                    onClick={() => onNavigate("results")}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white shadow-2xs hover:bg-indigo-700"
                  >
                    View Results &amp; Summaries
                  </button>
                )}
              </div>

              {run.error_message && (
                <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
                  <span>{run.error_message}</span>
                </div>
              )}

              {run.overview && (
                <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-3 lg:grid-cols-6">
                  <div>
                    <p className="text-[11px] font-medium text-slate-500">Pages Crawled</p>
                    <p className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
                      {run.overview.pages_crawled}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-slate-500">PDFs Discovered</p>
                    <p className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
                      {run.overview.total_pdfs_found}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-slate-500">Valid PDFs</p>
                    <p className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
                      {run.overview.valid_pdfs}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-slate-500">Newly Downloaded</p>
                    <p className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
                      {run.overview.new_pdfs_downloaded}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-slate-500">Reused Summaries</p>
                    <p className="mt-0.5 text-lg font-semibold text-blue-700 tabular-nums">
                      {run.overview.previous_pdfs_reused}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-slate-500">Failed / Skipped</p>
                    <p className="mt-0.5 text-lg font-semibold text-rose-700 tabular-nums">
                      {run.overview.failed_pdfs}
                    </p>
                  </div>
                </div>
              )}
            </div>

            {/* 8 Stages + Event Log */}
            <div className="grid gap-6 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <h2 className="text-sm font-semibold text-slate-900">8-Stage Workflow Pipeline</h2>
                <ol className="mt-4 space-y-2.5">
                  {run.stages.map((stage, idx) => (
                    <li
                      key={stage.key}
                      className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50/50 px-3.5 py-2.5"
                    >
                      <span className="text-xs font-medium text-slate-900">
                        {idx + 1}. {stage.label}
                      </span>
                      <StatusBadge status={stage.status} />
                    </li>
                  ))}
                </ol>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <h2 className="text-sm font-semibold text-slate-900">
                  Real-Time Backend Event Log
                </h2>
                {run.events && run.events.length > 0 ? (
                  <div className="mt-4 max-h-96 space-y-2.5 overflow-y-auto pr-1">
                    {(() => {
                      const stageStatusMap = new Map(
                        run.stages.map((s) => [s.key, s.status]),
                      );
                      return run.events.map((ev) => {
                        const resolvedStageStatus = stageStatusMap.get(ev.stage);
                        const displayStatus =
                          ev.status === "Running" &&
                          (run.status !== "Running" ||
                            (resolvedStageStatus && resolvedStageStatus !== "Running"))
                            ? resolvedStageStatus && resolvedStageStatus !== "Running"
                              ? resolvedStageStatus
                              : "Completed"
                            : ev.status;
                        return (
                          <div
                            key={ev.id}
                            className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 text-xs"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono text-[11px] font-medium text-indigo-700">
                                {ev.stage}
                              </span>
                              <div className="flex items-center gap-2">
                                <StatusBadge status={displayStatus} />
                                <span className="text-[11px] text-slate-400 tabular-nums">
                                  {new Date(ev.created_at).toLocaleTimeString()}
                                </span>
                              </div>
                            </div>
                            <p className="mt-1.5 text-slate-700">{ev.message}</p>
                          </div>
                        );
                      });
                    })()}
                  </div>
                ) : (
                  <p className="mt-4 text-xs text-slate-500">
                    Waiting for workflow events from backend...
                  </p>
                )}
              </div>
            </div>
          </>
        )
      )}
    </div>
  );
}
