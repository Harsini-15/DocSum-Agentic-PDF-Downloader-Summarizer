import type {
  CrawlResponse,
  DocumentsListResponse,
  EvaluationRunResponse,
  EvaluationSnapshot,
  EvaluationSummaryPair,
  HealthResponse,
  ProcessResponse,
  WorkflowRun,
} from "./types";

async function parseErrorDetail(response: Response): Promise<string> {
  let detail = `Request failed (${response.status})`;
  try {
    const payload = await response.json();
    if (typeof payload?.detail === "string") {
      detail = payload.detail;
    } else if (Array.isArray(payload?.detail) && payload.detail[0]?.msg) {
      detail = payload.detail[0].msg;
    }
  } catch {
    // keep fallback detail
  }
  return detail;
}

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers ?? {}),
    },
    ...options,
  });

  if (!response.ok) {
    throw new Error(await parseErrorDetail(response));
  }

  return (await response.json()) as T;
}

export const api = {
  getHealth: () => requestJson<HealthResponse>("/health"),

  crawlWebsite: (payload: {
    website_url: string;
    max_depth: number;
    max_pages: number;
    dynamic_bfs?: boolean;
  }) =>
    requestJson<CrawlResponse>("/crawl", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  startProcessAsync: (payload: {
    website_url: string;
    max_depth: number;
    max_pages: number;
    dynamic_bfs?: boolean;
    hf_token?: string;
  }) =>
    requestJson<{ run_id: string; status: string; website_url: string; message: string }>(
      "/process/async",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  processManualUrl: (payload: { pdf_url: string; hf_token?: string }) =>
    requestJson<ProcessResponse>("/manual/pdf-url", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  uploadManualPdf: async (file: File, hfToken?: string): Promise<ProcessResponse> => {
    const formData = new FormData();
    formData.append("file", file);
    if (hfToken && hfToken.trim()) {
      formData.append("hf_token", hfToken.trim());
    }
    const response = await fetch("/manual/upload", {
      method: "POST",
      body: formData,
    });
    if (!response.ok) {
      throw new Error(await parseErrorDetail(response));
    }
    return (await response.json()) as ProcessResponse;
  },

  getRun: (runId: string) => requestJson<WorkflowRun>(`/runs/${runId}`),

  listRuns: () => requestJson<{ total: number; runs: WorkflowRun[] }>("/runs"),

  getDocuments: (limit = 200) =>
    requestJson<DocumentsListResponse>(`/documents?limit=${limit}`),

  resetRegistry: () =>
    requestJson<{ status: string; message: string; deleted_files: number }>("/registry/reset", {
      method: "POST",
    }),

  getEvaluation: () => requestJson<EvaluationSnapshot>("/evaluation"),

  runAutoEvaluation: (payload?: {
    selected_document_names?: string[];
    reference_overrides?: Record<string, string>;
  }) =>
    requestJson<EvaluationRunResponse>("/evaluation/auto", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),

  computeEvaluation: (payload: {
    report_name: string;
    target_url?: string | null;
    ground_truth_urls: string[];
    summary_pairs: EvaluationSummaryPair[];
  }) =>
    requestJson<EvaluationRunResponse>("/evaluation/compute", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

};
