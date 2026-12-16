/** Mirrors the FastAPI response shapes (backend/agent/respond.py, backend/app/main.py). */

export type VerificationStatus = "verified" | "partial" | "unverified" | "not_applicable";

export interface Citation {
  n: number;
  source_ids: string[];
  document_id: number;
  ticker: string;
  company: string;
  fiscal_year: number;
  doc_type: string;
  page: number;
  label: string;
  source_url: string | null;
  snippet: string;
  highlights?: string[];
}

export interface Claim {
  text: string;
  value: number | null;
  unit: string | null;
  sources: string[];
  citations: number[];
  status: "verified" | "unverified" | "cited";
  reason?: string;
}

export interface EvidenceItem {
  id: string;
  label: string;
  document_id: number;
  ticker: string;
  fiscal_year: number;
  page: number;
  content: string;
  used: boolean;
  injection_flagged: boolean;
}

export interface ChartSpec {
  type: "line" | "bar";
  title: string;
  unit: string;
  x: string[];
  series: { name: string; values: (number | null)[] }[];
}

export interface Usage {
  llm_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  models: string[];
}

export interface Refusal {
  kind: "empty" | "too_long" | "advice" | "abuse" | "out_of_scope" | "no_data" | "error";
  message: string;
}

export interface AnswerResponse {
  answer: string;
  claims: Claim[];
  citations: Citation[];
  verification: {
    status: VerificationStatus;
    issues: string[];
    numbers_checked: number;
    numbers_verified: number;
  };
  chart: ChartSpec | null;
  question_type: string;
  follow_ups: string[];
  refusal: Refusal | null;
  disclaimer: string;
  evidence: EvidenceItem[];
  insufficient?: boolean;
  usage?: Usage;
  latency_ms?: number;
  model?: string;
  thread_id: string;
  request_id?: string;
  trace_id?: string | null;
  cached?: boolean;
}

export interface StepEvent {
  type: "step";
  node: string;
  label: string;
  detail: string;
}

export type AskEvent =
  | { type: "meta"; request_id: string; thread_id: string }
  | StepEvent
  | { type: "final"; response: AnswerResponse }
  | { type: "limit"; message: string }
  | { type: "error"; message: string; request_id?: string };

export interface CompanyDocument {
  id: number;
  ticker: string;
  fiscal_year: number;
  doc_type: string;
  title: string;
  num_pages: number;
  corpus: string;
}

export interface Company {
  ticker: string;
  name: string;
  sector: string | null;
  corpus: string;
  years: number[];
  documents: CompanyDocument[];
}

export interface ExampleQuestion {
  kind: string;
  question: string;
}

export interface PageResponse {
  document: {
    id: number;
    ticker: string;
    company: string;
    fiscal_year: number;
    doc_type: string;
    title: string;
    source_url: string | null;
    file_name: string;
    num_pages: number;
  };
  page_no: number;
  text: string;
  pdf_url: string | null;
}

export interface EvalSummary {
  n: number;
  accuracy: number | null;
  numeric_accuracy: number | null;
  confidently_wrong: number | null;
  refusal_accuracy: number | null;
  citation_precision: number | null;
  hit_at_5: number | null;
  mrr: number | null;
  faithfulness: number | null;
  explanation_score: number | null;
  latency_p50_ms: number;
  latency_p95_ms: number;
  cost_per_query_usd: number;
  by_type: Record<string, { n: number; accuracy: number | null }>;
}

export interface EvalRun {
  meta: { date: string; suite: string; config: string; label: string; llm: string; embedder: string };
  summary: EvalSummary;
  file: string;
}

export interface EvalsLatest {
  available: boolean;
  updated?: string;
  runs?: Record<string, EvalRun>;
  ablations?: Record<
    string,
    {
      date: string;
      llm: string;
      table: string;
      rows?: { config: string; label: string; summary: EvalSummary }[];
    }
  >;
  live?: {
    uptime_s: number;
    counters: Record<string, number>;
    cache_hit_rate: number | null;
    latency_ms: { p50: number | null; p95: number | null; window: number };
    verified_rate: number | null;
  };
}
