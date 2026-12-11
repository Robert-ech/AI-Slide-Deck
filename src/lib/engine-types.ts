// Types for the local integration: Daksh's metrics engine bundle and what the memo shows from it.
// See docs/INTEGRATION.md. No imports, so src/lib/types.ts can reference these without cycles.

/** Engine result.py statuses. not_meaningful: bad denominator (e.g. EBITDA <= 0); not_applicable: e.g. financial companies. */
export type EngineStatus = "ok" | "estimated" | "unavailable" | "not_meaningful" | "not_applicable";

export type EngineMetricValue = {
  value: number | null;
  unit: string;
  status: EngineStatus;
  formula: string;
  inputs: Record<string, unknown>;
  sources: string[];
  flags: string[];
  reason: string | null;
};

export type EngineSource = { id: string; form: string; filed: string; url: string; period?: string };
export type EngineCheck = { name: string; period: string; passed: boolean; detail: string };

export type EngineDebtInstrument = {
  name: string; member?: string; value: number | null; rate?: number | null; maturity?: string | null; tag?: string; accn?: string;
};
export type EngineDebtSegment = {
  name: string; seniority: string | null; secured: boolean | null; value: number | null; instruments: EngineDebtInstrument[];
  /** "untagged": a balance-sheet line no instrument tag covers; "adjustment": discounts etc. (negative = less). */
  kind?: "untagged" | "adjustment";
};
export type LeverageMultiple = { value: number; estimated: boolean };
export type EngineDebtReview = { flagged: { line: string; issue?: string; reason?: string }[]; applied: boolean; agrees?: boolean; note: string };
export type EngineDebtYear = {
  label: string; period_end: string; total: number | null; status: string; reason: string | null; segments: EngineDebtSegment[];
  /** How the split was made to add up (each change kept only if it does). */
  adjusted?: string[];
  /** Second opinion from the pipeline's LLM debt review, if it flagged lines for this year. */
  review?: EngineDebtReview;
};

/** Engine output (metrics.json), engine spec section 6. Only the parts the app reads are typed strictly. */
export type EngineMetricsFile = {
  company: { ticker: string; name: string; cik: string; sic?: string; sic_description?: string; fiscal_year_end?: string; kind?: string };
  periods: { headline: string; columns: string[]; labels: Record<string, string> };
  market?: { price?: number; as_of?: string; source?: string; currency?: string } | null;
  latest_10q?: { quarter: string; period_end: string; form: string; filed: string; accn: string; url: string } | null;
  metrics: Record<string, Record<string, EngineMetricValue>>;
  series: {
    annual_revenue?: { label: string; period_end: string; value: number | null; yoy: number | null; status: string }[];
    /** Last 8 quarters of revenue (10-Qs; Q4 = annual - Q1-Q3), for the quarterly revenue chart. */
    quarterly_revenue?: { label: string; period_end: string | null; value: number | null; status: string }[];
    margin_trend?: { label: string; period_end: string; gross: number | null; operating: number | null; net: number | null; ebitda: number | null; status: string }[];
    leverage_by_year?: { label: string; period_end: string; gross_leverage: number | null; net_leverage: number | null; total_funded_debt: number | null; ebitda: number | null; status: string }[];
    maturities?: { label: string; value: number | null; status: string }[];
    working_capital_days?: { label: string; period_end: string; status: string }[];
    debt_composition?: EngineDebtYear[];
  };
  sources: EngineSource[];
  checks: EngineCheck[];
  restatements?: unknown[];
  config_used?: Record<string, unknown>;
};

/** Saksham's context.py output. */
export type ContextFile = {
  company: { name: string; ticker: string; cik: string; industry?: string | null; description?: string | null };
  filing_text: { id: string; topic: string; supports: string[]; form: string; period_end: string; filed?: string; section: string; filing: string; text: string }[];
};

/** Dom's reputation.py output. */
export type ReputationFile = {
  reputation_flag: { unit: string; period: string; value: "Low" | "Medium" | "High" | null; link: string; sources?: unknown[]; spread_pct?: unknown };
  headlines: { date: string; tag: string; title: string; url: string; relevance?: "High" | "Medium" | "Low" | null; sentiment?: string | null; outlet?: string }[];
  reputation_summary: { text: string; sentiment?: "Positive" | "Neutral" | "Mixed" | "Negative" | null; legal_assessment?: string | null;
    key_points?: { point: string; impact: string; sources: string[] }[]; legal_excerpt?: string | null; as_of: string };
};

export type ManifestStep = { ok: boolean; seconds?: number; error?: string | null; output?: string | null };
export type BundleManifest = { ticker: string; created_at: string; pipeline_version?: number; steps: Record<string, ManifestStep> };

export type CrossCheckFile = {
  tolerance: number;
  flagged?: number;
  rows: { metric: string; period?: string; period_end: string; engine: number | null; source_check: number | null; diff_pct: number | null;
    flag: "ok" | "diff" | "missing_engine" | "missing_source_check" }[];
};

// ---- what the memo carries (Memo.engine)

export type CreditCell = {
  period: string;
  value: number | null;
  /** Display unit: USD, percent (points), multiple, days. */
  unit: "USD" | "percent" | "multiple" | "days";
  status: EngineStatus;
  reason: string | null;
  flags: string[];
  formula: string;
  sourceIds: string[];
};
export type CreditRow = { key: string; label: string; group: string; cells: CreditCell[] };

export type EngineMemoExtras = {
  headline: string;
  columns: string[];
  labels: Record<string, string>;
  table: CreditRow[];
  /** Single-value items: market, latest-quarter box, implied interest rate. */
  snapshot: (CreditCell & { key: string; label: string })[];
  latestQuarter: { label: string; periodEnd: string; form: string; sourceId: string } | null;
  debtComposition: (EngineDebtYear & { sourceIds: string[]; leverage?: { gross: LeverageMultiple | null; net: LeverageMultiple | null; sourceIds: string[] } })[];
  checks: EngineCheck[];
  reputation: {
    level: "Low" | "Medium" | "High" | null;
    /** Lender's-view sentiment from reputation.py (absent on older bundles). */
    sentiment?: "Positive" | "Neutral" | "Mixed" | "Negative" | null;
    summary: string;
    summarized: boolean;
    asOf: string;
    legalSourceId: string | null;
    headlines: { date: string; tag: string; title: string; sourceId: string }[];
  } | null;
  excerptCount: number;
  /** Company logo from the FMP profile, embedded as a data: URI so saved memos and PDFs keep it. */
  logo: string | null;
  crossCheck: CrossCheckFile | null;
  pipeline: { createdAt: string; failedSteps: string[] };
};
