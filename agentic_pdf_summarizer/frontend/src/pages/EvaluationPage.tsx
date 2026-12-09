import { useEffect, useState } from "react";
import { api } from "../api";
import type { EvaluationAvailableDocument, EvaluationSnapshot } from "../types";

const formatScore = (value: number | null | undefined) =>
  value == null ? "Not evaluated yet" : value.toFixed(2);

const formatSeconds = (value: number | null | undefined) =>
  value == null ? "Not measured yet" : `${value.toFixed(2)} s`;

export function EvaluationPage() {
  const [snapshot, setSnapshot] = useState<EvaluationSnapshot | null>(null);
  const [availableDocs, setAvailableDocs] = useState<EvaluationAvailableDocument[]>([]);
  const [referenceDrafts, setReferenceDrafts] = useState<Record<string, string>>({});
  const [expandedDoc, setExpandedDoc] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadEvaluation = async () => {
    setLoading(true);
    setError(null);
    try {
      const report = await api.getEvaluation();
      setSnapshot(report);
      const docs = report.available_documents || [];
      setAvailableDocs(docs);
      const drafts: Record<string, string> = {};
      for (const d of docs) {
        drafts[d.document_name] = d.reference_summary;
      }
      setReferenceDrafts(drafts);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Failed to load evaluation metrics.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadEvaluation();
  }, []);

  const handleSaveEvaluation = async () => {
    setEvaluating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.runAutoEvaluation({
        reference_overrides: referenceDrafts,
      });
      setSnapshot(res.metrics);
      downloadEvaluationText(res.metrics);
      setNotice(`Evaluated ${availableDocs.length} PDF(s), saved to SQLite, and downloaded docsum_evaluation_report.txt.`);
    } catch (evalError) {
      setError(evalError instanceof Error ? evalError.message : "Failed to compute evaluation metrics.");
    } finally {
      setEvaluating(false);
    }
  };

  const downloadEvaluationText = (reportSnapshot: EvaluationSnapshot) => {
    const gA = reportSnapshot.group_a;
    const gB = reportSnapshot.group_b;
    const lines: string[] = [
      "DocSum — Evaluation Report",
      `Generated At: ${reportSnapshot.generated_at}`,
      `Target URL: ${reportSnapshot.target_url || "N/A"}`,
      "",
      "=== Summary Metrics ===",
      `1. PDF Detection Rate: ${gA.pdf_detection_rate.detection_rate_pct != null ? `${gA.pdf_detection_rate.detection_rate_pct.toFixed(2)}%` : "N/A"} (${gA.pdf_detection_rate.correctly_detected_pdf_links}/${gA.pdf_detection_rate.total_known_pdf_links})`,
      `2. Download Success Rate: ${gA.download_success_rate.download_success_rate_pct != null ? `${gA.download_success_rate.download_success_rate_pct.toFixed(2)}%` : "N/A"} (${gA.download_success_rate.successfully_downloaded_pdfs}/${gA.download_success_rate.total_detected_valid_pdfs})`,
      `3. SacreBLEU Score: Corpus BLEU-4 = ${formatScore(gA.bleu_score.corpus_bleu_4)} | Avg BLEU-1 = ${formatScore(gA.bleu_score.average_bleu_1)} | Avg BLEU-4 = ${formatScore(gA.bleu_score.average_bleu_4)}`,
      `4. ROUGE-L (F1): ${gA.rouge_l.average_rouge_l_f1 != null ? `${gA.rouge_l.average_rouge_l_f1.toFixed(2)}%` : "N/A"} (P: ${formatScore(gA.rouge_l.average_rouge_l_precision)}%, R: ${formatScore(gA.rouge_l.average_rouge_l_recall)}%)`,
      `5. Semantic Similarity (${gA.semantic_comparison?.model_name || "sentence-transformers/all-MiniLM-L6-v2"}): ${gA.semantic_comparison?.average_semantic_similarity != null ? `${gA.semantic_comparison.average_semantic_similarity.toFixed(2)}%` : "N/A"}`,
      "",
      "=== Per-Document Breakdown ===",
    ];
    for (const row of gA.rouge_l.per_document || []) {
      const b = gA.bleu_score.per_document.find((item) => item.document_name === row.document_name);
      const s = gA.semantic_comparison?.per_document.find((item) => item.document_name === row.document_name);
      lines.push(
        `- ${row.document_name}: BLEU-1=${b ? b.bleu_1.toFixed(2) : "N/A"}, BLEU-4=${b ? b.bleu_4.toFixed(2) : "N/A"}, ROUGE-L F1=${row.rouge_l_f1.toFixed(2)}%, P=${row.rouge_l_precision.toFixed(2)}%, R=${row.rouge_l_recall.toFixed(2)}%, SemanticSim=${s ? `${s.semantic_similarity.toFixed(2)}%` : "N/A"}`
      );
    }
    lines.push(
      "",
      "=== Processing Time (SQLite) ===",
      `Documents Measured: ${gB.processing_time.documents_measured}`,
      `Avg Total / Document: ${formatSeconds(gB.processing_time.avg_total_time_per_doc_sec)}`,
      `Avg Download Time: ${formatSeconds(gB.processing_time.avg_download_time_sec)}`,
      `Avg Extraction Time: ${formatSeconds(gB.processing_time.avg_extraction_time_sec)}`,
      `Avg Summarization Time: ${formatSeconds(gB.processing_time.avg_summarization_time_sec)}`,
      `Avg Time / Page: ${formatSeconds(gB.processing_time.avg_processing_time_per_page_sec)}`
    );
    const blob = new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "docsum_evaluation_report.txt";
    a.click();
    URL.revokeObjectURL(url);
  };

  const det = snapshot?.group_a.pdf_detection_rate;
  const dl = snapshot?.group_a.download_success_rate;
  const bleu = snapshot?.group_a.bleu_score;
  const rouge = snapshot?.group_a.rouge_l;
  const semantic = snapshot?.group_a.semantic_comparison;
  const procTime = snapshot?.group_b.processing_time;

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900">
            Evaluation Metrics
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Workflow-specific evaluation of the PDFs found in the current submitted URL using SacreBLEU, ROUGE-L, and all-MiniLM-L6-v2.
          </p>
          {snapshot?.target_url && (
            <p className="mt-1 text-xs font-medium text-indigo-700">
              Current Workflow URL: <span className="font-mono">{snapshot.target_url}</span>
            </p>
          )}
        </div>

        <button
          type="button"
          disabled={evaluating || availableDocs.length === 0}
          onClick={() => void handleSaveEvaluation()}
          className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-2xs hover:bg-indigo-700 disabled:opacity-60"
        >
          {evaluating ? "Saving..." : "Save Evaluation"}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          {error}
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      {loading && !snapshot ? (
        <div className="flex items-center justify-center rounded-xl border border-slate-200 bg-white p-12 text-sm text-slate-500">
          Loading evaluation data...
        </div>
      ) : (
        <>
          {/* Mandatory Evaluation Metrics (4 Cards) */}
          <section className="space-y-4">
            <h2 className="text-base font-semibold text-slate-900">
              Evaluation Metrics
            </h2>

            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
              {/* 1. PDF Detection Rate */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <p className="text-xs font-medium text-slate-500">1. PDF Detection Rate</p>
                <p className="mt-2 text-2xl font-semibold text-slate-900 tabular-nums">
                  {det?.detection_rate_pct != null
                    ? `${det.detection_rate_pct.toFixed(2)}%`
                    : "Not evaluated yet"}
                </p>
                <p className="mt-2 text-xs text-slate-600 tabular-nums">
                  {det && det.total_known_pdf_links > 0
                    ? `${det.correctly_detected_pdf_links} / ${det.total_known_pdf_links} PDF links detected`
                    : det?.note || "Run a workflow to detect PDF links."}
                </p>
                <p className="mt-2 font-mono text-[11px] text-slate-400">
                  (Detected / Total Known) × 100
                </p>
              </div>

              {/* 2. Download Success Rate */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <p className="text-xs font-medium text-slate-500">2. Download Success Rate</p>
                <p className="mt-2 text-2xl font-semibold text-slate-900 tabular-nums">
                  {dl?.download_success_rate_pct != null
                    ? `${dl.download_success_rate_pct.toFixed(2)}%`
                    : "N/A (0 valid PDFs)"}
                </p>
                <p className="mt-2 text-xs text-slate-600 tabular-nums">
                  {dl && dl.total_detected_valid_pdfs > 0
                    ? `${dl.successfully_downloaded_pdfs} / ${dl.total_detected_valid_pdfs} valid PDFs saved (${dl.failed_downloads} failed)`
                    : "Waiting for valid PDF detections."}
                </p>
                <p className="mt-2 font-mono text-[11px] text-slate-400">
                  (Saved Valid PDFs / Valid Detected) × 100
                </p>
              </div>

              {/* 3. BLEU Score */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <p className="text-xs font-medium text-slate-500">3. SacreBLEU Score</p>
                <p className="mt-2 text-2xl font-semibold text-slate-900 tabular-nums">
                  {bleu?.corpus_bleu_4 != null
                    ? formatScore(bleu.corpus_bleu_4)
                    : "Not evaluated yet"}
                </p>
                <p className="mt-2 text-xs text-slate-600 tabular-nums">
                  {bleu && bleu.evaluated_count > 0
                    ? `Avg BLEU-1: ${formatScore(bleu.average_bleu_1)} | BLEU-4: ${formatScore(bleu.average_bleu_4)} (${bleu.evaluated_count} docs)`
                    : bleu?.note || "Select PDFs to compute BLEU."}
                </p>
                <p className="mt-2 text-[11px] text-slate-400">
                  SacreBLEU (13a tokenizer) corpus &amp; sentence overlap.
                </p>
              </div>

              {/* 4. ROUGE-L */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <p className="text-xs font-medium text-slate-500">4. ROUGE-L (F1)</p>
                <p className="mt-2 text-2xl font-semibold text-slate-900 tabular-nums">
                  {rouge?.average_rouge_l_f1 != null
                    ? `${rouge.average_rouge_l_f1.toFixed(2)}%`
                    : "Not evaluated yet"}
                </p>
                <p className="mt-2 text-xs text-slate-600 tabular-nums">
                  {rouge && rouge.evaluated_count > 0
                    ? `P: ${formatScore(rouge.average_rouge_l_precision)}% | R: ${formatScore(rouge.average_rouge_l_recall)}% (${rouge.evaluated_count} docs)`
                    : rouge?.note || "Select PDFs to compute ROUGE-L."}
                </p>
                <p className="mt-2 text-[11px] text-slate-400">
                  Longest common subsequence similarity (0–100).
                </p>
              </div>

              {/* 5. Semantic Comparison (all-MiniLM-L6-v2) */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
                <p className="text-xs font-medium text-slate-500">5. Semantic Similarity</p>
                <p className="mt-2 text-2xl font-semibold text-slate-900 tabular-nums">
                  {semantic?.average_semantic_similarity != null
                    ? `${semantic.average_semantic_similarity.toFixed(2)}%`
                    : "Not evaluated yet"}
                </p>
                <p className="mt-2 text-xs text-slate-600 tabular-nums">
                  {semantic && semantic.evaluated_count > 0
                    ? `BART vs. Human Ref (${semantic.evaluated_count} docs)`
                    : semantic?.note || "Select PDFs to compare."}
                </p>
                <p className="mt-2 text-[11px] text-slate-400">
                  Model: {semantic?.model_name || "sentence-transformers/all-MiniLM-L6-v2"}
                </p>
              </div>
            </div>

            {/* Per-document BLEU / ROUGE-L Table */}
            {((bleu?.per_document?.length ?? 0) > 0 || (rouge?.per_document?.length ?? 0) > 0) && (
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs">
                <div className="border-b border-slate-200 px-5 py-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
                    Per-Document BLEU &amp; ROUGE-L Breakdown
                  </h3>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                      <tr>
                        <th className="px-5 py-2.5 font-medium">Document</th>
                        <th className="px-4 py-2.5 font-medium">BLEU-1</th>
                        <th className="px-4 py-2.5 font-medium">BLEU-4</th>
                        <th className="px-4 py-2.5 font-medium">ROUGE-L F1</th>
                        <th className="px-4 py-2.5 font-medium">Precision</th>
                        <th className="px-4 py-2.5 font-medium">Recall</th>
                        <th className="px-5 py-2.5 font-medium">Semantic Sim (MiniLM)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 tabular-nums">
                      {(rouge?.per_document || []).map((row, idx) => {
                        const bleuRow = bleu?.per_document.find(
                          (b) => b.document_name === row.document_name
                        );
                        const semRow = semantic?.per_document.find(
                          (s) => s.document_name === row.document_name
                        );
                        return (
                          <tr key={`${row.document_name}-${idx}`}>
                            <td className="px-5 py-2.5 font-medium text-slate-900">
                              {row.document_name}
                            </td>
                            <td className="px-4 py-2.5 text-slate-700">
                              {bleuRow ? formatScore(bleuRow.bleu_1) : "—"}
                            </td>
                            <td className="px-4 py-2.5 text-slate-700">
                              {bleuRow ? formatScore(bleuRow.bleu_4) : "—"}
                            </td>
                            <td className="px-4 py-2.5 font-medium text-indigo-700">
                              {row.rouge_l_f1.toFixed(2)}%
                            </td>
                            <td className="px-4 py-2.5 text-slate-600">
                              {row.rouge_l_precision.toFixed(2)}%
                            </td>
                            <td className="px-4 py-2.5 text-slate-600">
                              {row.rouge_l_recall.toFixed(2)}%
                            </td>
                            <td className="px-5 py-2.5 font-medium text-emerald-700">
                              {semRow ? `${semRow.semantic_similarity.toFixed(2)}%` : "—"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>

          {/* Human Reference Summary Drafts */}
          {availableDocs.length > 0 && (
            <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs">
              <div className="border-b border-slate-200 px-5 py-3.5">
                <h3 className="text-sm font-semibold text-slate-900">
                  Human Reference Summary Drafts ({availableDocs.length})
                </h3>
                <p className="text-xs text-slate-500">
                  Reference drafts used to score SacreBLEU, ROUGE-L (F1), and semantic similarity across all completed PDFs.
                </p>
              </div>

              <div className="divide-y divide-slate-100">
                {availableDocs.map((doc, idx) => {
                  const isOpen = expandedDoc === doc.document_name;
                  return (
                    <div key={doc.document_name} className="px-5 py-3">
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-3 text-xs font-medium text-slate-900">
                          <span className="text-slate-400 tabular-nums">{idx + 1}.</span>
                          <span>{doc.document_name}</span>
                          <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-normal text-slate-600">
                            {doc.has_ccac_reference ? "Human Reference Draft" : "Source Abstract"}
                          </span>
                        </div>

                        <button
                          type="button"
                          onClick={() => setExpandedDoc(isOpen ? null : doc.document_name)}
                          className="text-xs font-medium text-indigo-600 hover:underline"
                        >
                          {isOpen ? "Hide Reference Draft" : "View / Edit Reference Draft"}
                        </button>
                      </div>

                      {isOpen && (
                        <div className="mt-3 grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 md:grid-cols-2">
                          <div>
                            <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                              Generated BART Overview
                            </p>
                            <p className="text-xs leading-relaxed text-slate-700">
                              {doc.generated_summary}
                            </p>
                          </div>
                          <div>
                            <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                              Human Reference Summary Draft
                            </label>
                            <textarea
                              rows={4}
                              value={referenceDrafts[doc.document_name] ?? doc.reference_summary}
                              onChange={(e) =>
                                setReferenceDrafts((prev) => ({
                                  ...prev,
                                  [doc.document_name]: e.target.value,
                                }))
                              }
                              className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-indigo-600 focus:outline-none"
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* Processing Time (Measured SQLite Timestamps) */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
            <h3 className="text-sm font-semibold text-slate-900">
              Processing Time (Measured SQLite Timestamps)
            </h3>
            <dl className="mt-4 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-slate-500">Documents Measured</dt>
                <dd className="mt-1 text-base font-semibold text-slate-900 tabular-nums">
                  {procTime?.documents_measured ?? 0}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-slate-500">Avg Total / Document</dt>
                <dd className="mt-1 text-base font-semibold text-slate-900 tabular-nums">
                  {formatSeconds(procTime?.avg_total_time_per_doc_sec)}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-slate-500">Avg Download Time</dt>
                <dd className="mt-1 font-semibold text-slate-800 tabular-nums">
                  {formatSeconds(procTime?.avg_download_time_sec)}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-slate-500">Avg Extraction / Summarization</dt>
                <dd className="mt-1 font-semibold text-slate-800 tabular-nums">
                  {formatSeconds(procTime?.avg_extraction_time_sec)} /{" "}
                  {formatSeconds(procTime?.avg_summarization_time_sec)}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-slate-500">Fresh Workflow Run Avg</dt>
                <dd className="mt-1 font-semibold text-slate-800 tabular-nums">
                  {formatSeconds(procTime?.avg_fresh_workflow_time_sec)}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-slate-500">Repeat-Run Reuse Avg</dt>
                <dd className="mt-1 font-semibold text-blue-700 tabular-nums">
                  {formatSeconds(procTime?.avg_reused_workflow_time_sec)}
                </dd>
              </div>
            </dl>
          </section>
        </>
      )}
    </div>
  );
}
