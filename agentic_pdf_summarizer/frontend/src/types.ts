export type PageKey = "submit" | "workflow" | "results" | "evaluation";

export interface HealthResponse {
  status: string;
  database_connected: boolean;
  hf_token_configured: boolean;
  bart_model: string;
  total_documents_in_registry: number;
}

export interface DiscoveredPDFItem {
  pdf_url: string;
  document_name: string;
  source_page_url: string;
  discovery_method: string;
  content_type?: string | null;
  http_status?: number | null;
}

export interface CrawlErrorItem {
  url: string;
  error_type: string;
  message: string;
  status_code?: number | null;
}

export interface CrawlResponse {
  website_url: string;
  normalized_start_url: string;
  pages_crawled: number;
  crawled_pages: string[];
  blocked_pages?: string[];
  total_pdfs_found: number;
  discovered_pdfs: DiscoveredPDFItem[];
  candidate_links_checked: number;
  blocked_by_protection: boolean;
  crawl_time_sec: number;
  errors: CrawlErrorItem[];
}

export interface WorkflowStage {
  key: string;
  label: string;
  status: "Pending" | "Running" | "Completed" | "Skipped" | "Failed" | "Blocked";
}

export interface WorkflowEvent {
  id: number;
  stage: string;
  status: string;
  message: string;
  details?: Record<string, unknown> | null;
  created_at: string;
}

export interface DocumentResultItem {
  id?: number | null;
  document_name: string;
  source_url: string;
  pdf_url?: string;
  source_page_url?: string | null;
  download_status: string;
  processing_status: string;
  summary?: string | null;
  error_message?: string | null;
  first_seen_at?: string | null;
  last_seen_at?: string | null;
  downloaded_at?: string | null;
  processed_at?: string | null;
  page_count?: number | null;
  sha256_checksum?: string | null;
  is_reused?: boolean;
  processing_time_sec?: number | null;
  total_time_sec?: number | null;
  download_time_sec?: number | null;
  extraction_time_sec?: number | null;
  summarization_time_sec?: number | null;
}

export interface ProcessingOverview {
  website_url: string;
  pages_crawled: number;
  blocked_pages?: number;
  total_pdfs_found: number;
  valid_pdfs: number;
  new_pdfs_downloaded: number;
  new_pdfs_processed: number;
  previous_pdfs_reused: number;
  successfully_processed_pdfs: number;
  failed_pdfs: number;
  blocked_by_protection: boolean;
  crawl_time_sec: number;
  total_workflow_time_sec: number;
}

export interface ProcessResponse {
  run_id: string;
  status: string;
  website_url: string;
  total_pdfs_found: number;
  valid_pdfs: number;
  new_pdfs_processed: number;
  previous_pdfs_reused: number;
  failed_pdfs: number;
  overview: ProcessingOverview;
  documents: DocumentResultItem[];
  crawled_pages: string[];
  errors: Record<string, unknown>[];
}

export interface WorkflowRun {
  run_id: string;
  website_url: string;
  mode: string;
  status: string;
  current_stage: string;
  stages: WorkflowStage[];
  overview?: ProcessingOverview | null;
  documents: DocumentResultItem[];
  crawled_pages: string[];
  events?: WorkflowEvent[];
  error_message?: string | null;
  started_at: string;
  completed_at?: string | null;
}

export interface DocumentsListResponse {
  total: number;
  stats: {
    total: number;
    downloaded: number;
    completed: number;
    failed: number;
  };
  documents: DocumentResultItem[];
}

export interface EvaluationMetricRow {
  metric: string;
  value: string;
}

export interface EvaluationSummaryPair {
  document_name: string;
  generated_summary: string;
  reference_summary: string;
}

export interface BleuDocumentScore {
  document_name: string;
  bleu_1: number;
  bleu_4: number;
}

export interface BleuScores {
  evaluated_count: number;
  average_bleu_1: number | null;
  average_bleu_4: number | null;
  corpus_bleu_4: number | null;
  per_document: BleuDocumentScore[];
  note?: string;
}

export interface RougeDocumentScore {
  document_name: string;
  rouge_l_f1: number;
  rouge_l_precision: number;
  rouge_l_recall: number;
}

export interface SemanticComparisonDocument {
  document_name: string;
  semantic_similarity: number;
}

export interface SemanticComparisonScores {
  model_name: string;
  evaluated_count: number;
  average_semantic_similarity: number | null;
  per_document: SemanticComparisonDocument[];
  note?: string;
}

export interface RougeLScores {
  evaluated_count: number;
  average_rouge_l_f1: number | null;
  average_rouge_l_precision: number | null;
  average_rouge_l_recall: number | null;
  per_document: RougeDocumentScore[];
  note?: string;
}

export interface ProcessingTimeMetrics {
  documents_measured: number;
  avg_download_time_sec: number | null;
  avg_extraction_time_sec: number | null;
  avg_summarization_time_sec: number | null;
  avg_total_time_per_doc_sec: number | null;
  avg_processing_time_per_page_sec: number | null;
  avg_fresh_workflow_time_sec: number | null;
  avg_reused_workflow_time_sec: number | null;
}

export interface EvaluationAvailableDocument {
  document_name: string;
  pdf_url: string;
  generated_summary: string;
  reference_summary: string;
  has_ccac_reference: boolean;
}

export interface EvaluationSnapshot {
  generated_at: string;
  data_source: string;
  report_name?: string | null;
  target_url?: string | null;
  available_documents?: EvaluationAvailableDocument[];
  evaluation_summary_table: EvaluationMetricRow[];
  group_a: {
    ground_truth_urls: string[];
    pdf_detection_rate: {
      total_known_pdf_links: number;
      correctly_detected_pdf_links: number;
      missed_pdf_links: string[];
      extra_detected_pdf_links: string[];
      detection_rate_pct: number | null;
      note?: string;
    };
    download_success_rate: {
      total_detected_valid_pdfs: number;
      successfully_downloaded_pdfs: number;
      failed_downloads: number;
      download_success_rate_pct: number | null;
      effective_availability_pct: number | null;
      new_downloads: number;
      skipped_dups: number;
    };
    bleu_score: BleuScores;
    rouge_l: RougeLScores;
    semantic_comparison?: SemanticComparisonScores;
  };
  group_b: {
    processing_time: ProcessingTimeMetrics;
  };
}

export interface EvaluationRunResponse {
  id: number;
  report_name: string;
  target_url: string | null;
  metrics: EvaluationSnapshot;
  created_at: string;
}
