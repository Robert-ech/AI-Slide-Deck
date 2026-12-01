// Reads a pipeline bundle (data/bundles/<TICKER>/) and converts it to Vidit's Memo shape.
// Daksh's engine replaces buildFinancials() as the source of every number; see docs/INTEGRATION.md.
import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import type {
  BundleManifest, ContextFile, CreditCell, CreditRow, CrossCheckFile, EngineMemoExtras, EngineMetricsFile,
  EngineMetricValue, ReputationFile,
} from "./engine-types";
import { humanizeDetail } from "./engine-format";
import type { DebtMaturitySchedule, FinancialFact, Metric, Source, TrendPoint } from "./types";

export { humanizeDetail };

export type EngineBundle = {
  ticker: string;
  dir: string;
  manifest: BundleManifest | null;
  metrics: EngineMetricsFile;
  context: ContextFile | null;
  reputation: ReputationFile | null;
  crossCheck: CrossCheckFile | null;
};

const TICKER = /^[A-Z][A-Z.-]{0,7}$/;

export function bundlesDir(root = process.cwd()): string {
  return process.env.ENGINE_BUNDLES_DIR ? path.resolve(process.env.ENGINE_BUNDLES_DIR) : path.join(root, "data", "bundles");
}

function readJson<T>(file: string): T | null {
  if (!existsSync(file)) return null;
  return JSON.parse(readFileSync(file, "utf8")) as T;
}

export function loadBundle(ticker: string, dir = bundlesDir()): EngineBundle | null {
  const t = ticker.trim().toUpperCase();
  if (!TICKER.test(t)) throw new Error(`Invalid ticker: ${ticker}`);
  const bundleDir = path.join(dir, t);
  const metrics = readJson<EngineMetricsFile>(path.join(bundleDir, "metrics.json"));
  if (!metrics) return null;
  if (!metrics.metrics || !metrics.periods?.headline || !Array.isArray(metrics.sources)) {
    throw new Error(`${t}: metrics.json is not engine output (missing metrics, periods or sources).`);
  }
  if (metrics.company?.ticker && metrics.company.ticker.toUpperCase() !== t) {
    throw new Error(`${t}: metrics.json belongs to ${metrics.company.ticker}.`);
  }
  const optional = <T>(name: string): T | null => {
    try { return readJson<T>(path.join(bundleDir, name)); } catch { return null; }
  };
  return {
    ticker: t, dir: bundleDir, metrics,
    manifest: optional<BundleManifest>("manifest.json"),
    context: optional<ContextFile>("context.json"),
    reputation: optional<ReputationFile>("reputation.json"),
    crossCheck: optional<CrossCheckFile>("cross_check.json"),
  };
}

/** Runs `python3 pipeline/run.py TICKER` (local single-analyst app). */
export function runPipeline(ticker: string, root = process.cwd()): Promise<string> {
  const t = ticker.trim().toUpperCase();
  if (!TICKER.test(t)) return Promise.reject(new Error(`Invalid ticker: ${ticker}`));
  const python = process.env.PYTHON_BIN || "python3";
  const script = path.join(root, "pipeline", "run.py");
  const args = [script, t, ...(process.env.ENGINE_BUNDLES_DIR ? ["--bundles-dir", bundlesDir(root)] : [])];
  const timeout = Number(process.env.PIPELINE_TIMEOUT_MS || 15 * 60 * 1000);
  return new Promise((resolve, reject) => {
    execFile(python, args, { cwd: root, timeout, maxBuffer: 8 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (error) {
        const tail = `${stdout}\n${stderr}`.trim().split("\n").slice(-6).join(" | ");
        reject(new Error(`Pipeline failed for ${t}: ${tail || error.message}`));
      } else resolve(stdout);
    });
  });
}

/** Load the bundle, running the pipeline first when it is missing or a refresh is asked for. */
export async function getEngineBundle(ticker: string, options: { refresh?: boolean; root?: string } = {}): Promise<EngineBundle> {
  const root = options.root ?? process.cwd();
  const dir = bundlesDir(root);
  let bundle = options.refresh ? null : loadBundle(ticker, dir);
  if (!bundle) {
    if (process.env.ENGINE_AUTORUN === "0") {
      throw new Error(`No engine bundle for ${ticker.toUpperCase()}. Run: python3 pipeline/run.py ${ticker.toUpperCase()}`);
    }
    await runPipeline(ticker, root);
    bundle = loadBundle(ticker, dir);
    if (!bundle) throw new Error(`The pipeline ran but wrote no metrics.json for ${ticker.toUpperCase()}. See data/bundles/${ticker.toUpperCase()}/manifest.json.`);
  }
  return bundle;
}

// ---------------------------------------------------------------- mapping tables

/** Engine metric -> the ids Vidit's page 1, insights and fallback observations already read. */
const APP_IDS: Record<string, { id: string; label: string }> = {
  revenue: { id: "revenue", label: "Revenue" },
  revenue_yoy: { id: "revenue-growth", label: "Revenue growth" },
  gross_margin: { id: "gross-margin", label: "Gross margin" },
  ebitda: { id: "ebitda", label: "EBITDA" },
  cash: { id: "cash", label: "Cash" },
  total_funded_debt: { id: "debt", label: "Total funded debt" },
  gross_leverage: { id: "leverage", label: "Gross leverage" },
  fccr: { id: "fccr", label: "Fixed charge coverage" },
};

const LABELS: Record<string, string> = {
  revenue: "Revenue", revenue_yoy: "Revenue growth", revenue_cagr_3y: "Revenue CAGR (3y)",
  latest_quarter_revenue: "Latest quarter revenue", ytd_revenue: "Year-to-date revenue", ebitda: "EBITDA",
  gross_margin: "Gross margin", operating_margin: "Operating margin", net_margin: "Net margin", ebitda_margin: "EBITDA margin",
  gross_margin_change_bp: "Gross margin change", operating_margin_change_bp: "Operating margin change",
  ebitda_margin_change_bp: "EBITDA margin change", total_funded_debt: "Total funded debt", net_debt: "Net debt",
  gross_leverage: "Gross leverage", net_leverage: "Net leverage", interest_coverage: "Interest coverage",
  fccr: "Fixed charge coverage", fccr_reference: "FCCR reference", maturities: "Maturities",
  largest_maturity: "Largest maturity", peak_2y_window_share: "Peak 2-year maturity share",
  implied_interest_rate: "Implied interest rate", cash_to_debt: "Cash / debt", cash: "Cash",
  current_ratio: "Current ratio", quick_ratio: "Quick ratio", dio: "Inventory days", dso: "Receivable days",
  dpo: "Payable days", ccc: "Cash conversion cycle", cfo: "Cash from operations", capex: "Capex", fcf: "Free cash flow",
  distributions: "Distributions", market_cap: "Market cap", enterprise_value: "Enterprise value", ev_to_ebitda: "EV / EBITDA",
};

/** Rows of the 3-fiscal-year table on page 3, in display order. */
const TABLE: [string, string][] = [
  ["revenue", "Growth"], ["revenue_yoy", "Growth"], ["ebitda", "Profitability"], ["ebitda_margin", "Profitability"],
  ["gross_margin", "Profitability"], ["operating_margin", "Profitability"], ["net_margin", "Profitability"],
  ["total_funded_debt", "Leverage & coverage"], ["net_debt", "Leverage & coverage"], ["gross_leverage", "Leverage & coverage"],
  ["net_leverage", "Leverage & coverage"], ["interest_coverage", "Leverage & coverage"], ["fccr", "Leverage & coverage"],
  ["cash", "Liquidity & cash flow"], ["current_ratio", "Liquidity & cash flow"], ["quick_ratio", "Liquidity & cash flow"],
  ["fcf", "Liquidity & cash flow"], ["distributions", "Liquidity & cash flow"],
  ["dso", "Working capital"], ["dio", "Working capital"], ["dpo", "Working capital"], ["ccc", "Working capital"],
];

/** Single values next to the table (the latest-quarter 10-Q revenue box is added first when present). */
const SNAPSHOT = ["market_cap", "enterprise_value", "ev_to_ebitda", "implied_interest_rate", "fccr_reference"];

/** Saksham's context.py `supports` names -> engine metric names (null: no engine metric yet). */
export const SUPPORTS_TO_ENGINE: Record<string, string | null> = {
  interest_expense: "interest_coverage", debt_rate_weighted: "implied_interest_rate", floating_rate_share: null,
  maturity_y1: "maturities", ltd_total: "total_funded_debt", fixed_charge_coverage_ratio: "fccr",
  net_debt_to_ebitda: "net_leverage", beta: null, annualized_volatility: null, customer_concentration: null,
  seasonality_peak_quarter_share: null, revenue_quarterly: "latest_quarter_revenue", cogs: "gross_margin",
  sga: "operating_margin", da: "ebitda", ebitda: "ebitda", ebitda_margin: "ebitda_margin", gross_margin: "gross_margin",
  operating_margin: "operating_margin", cfo: "cfo", capex: "capex", dividends: "distributions", buybacks: "distributions",
  debt_repaid: "total_funded_debt", debt_issued: "total_funded_debt", net_interest_nonoperating: "interest_coverage",
  income_tax_expense: "fccr", pretax_income: "net_margin", net_income: "net_margin", cash: "cash", st_investments: "net_debt",
  current_ratio: "current_ratio", quick_ratio: "quick_ratio", total_debt: "total_funded_debt", net_debt: "net_debt",
  revenue: "revenue", revenue_yoy: "revenue_yoy", revenue_qoq: "latest_quarter_revenue", revenue_cagr_3y: "revenue_cagr_3y",
  net_margin: "net_margin", revenue_by_segment: "revenue", revenue_by_region: "revenue",
};

// ---------------------------------------------------------------- helpers

export function accessionFromUrl(url: string): string | null {
  const match = /\/edgar\/data\/\d+\/(\d{18})\//.exec(url);
  if (!match) return null;
  const a = match[1];
  return `${a.slice(0, 10)}-${a.slice(10, 12)}-${a.slice(12)}`;
}

function displayUnit(unit: string): CreditCell["unit"] {
  if (unit === "usd") return "USD";
  if (unit === "fraction" || unit === "bp") return "percent";
  if (unit === "days") return "days";
  return "multiple";
}

function displayValue(v: EngineMetricValue): number | null {
  if (v.value === null || v.value === undefined || !Number.isFinite(v.value)) return null;
  if (v.unit === "fraction") return v.value * 100;
  if (v.unit === "bp") return v.value / 100;
  return v.value;
}

function appStatus(v: EngineMetricValue): Metric["status"] {
  if (v.status === "unavailable" || v.value === null) return "unavailable";
  if (v.status === "estimated") return "estimated";
  return v.formula.startsWith("reported") ? "reported" : "calculated";
}

function readableFormula(formula: string): string {
  return formula.replace(/_/g, " ").replace(/\bda\b/g, "D&A");
}

function fySortKey(label: string): string {
  const m = /^FY(\d{4})$/.exec(label);
  return m ? m[1] : label;
}

// ---------------------------------------------------------------- conversion

export type MemoParts = {
  company: { name: string; ticker: string; cik: string; description?: string; kind: "public" };
  periodLabel: string;
  facts: FinancialFact[];
  metrics: Metric[];
  annualTrends: TrendPoint[];
  quarterlyTrends: TrendPoint[];
  sources: Source[];
  debtMaturities?: DebtMaturitySchedule;
  warnings: string[];
  engine: EngineMemoExtras;
};

export function bundleToMemoParts(bundle: EngineBundle): MemoParts {
  const m = bundle.metrics;
  const ticker = bundle.ticker;
  const headline = m.periods.headline;
  const columns = [...m.periods.columns].sort((a, b) => fySortKey(a).localeCompare(fySortKey(b)));
  const labels = m.periods.labels ?? {};
  const warnings: string[] = [];

  // period label -> period end date
  const periodEnd = new Map<string, string>();
  for (const list of [m.series.annual_revenue, m.series.margin_trend, m.series.leverage_by_year, m.series.working_capital_days, m.series.debt_composition]) {
    for (const p of list ?? []) if (p.period_end) periodEnd.set(p.label, p.period_end);
  }
  if (m.latest_10q) { periodEnd.set(m.latest_10q.quarter, m.latest_10q.period_end); periodEnd.set("LTM", m.latest_10q.period_end); }

  // ---- sources: engine S-ids -> sec:<accession>
  const sources: Source[] = [];
  const sourceId = new Map<string, string>();
  const sourceById = new Map<string, Source>();
  for (const s of m.sources) {
    const accn = accessionFromUrl(s.url);
    const id = accn ? `sec:${accn}` : `engine:${ticker}:${s.id}`;
    sourceId.set(s.id, id);
    if (!sourceById.has(id)) {
      const src: Source = {
        id, title: `${ticker} ${s.form} filed ${s.filed}${s.period ? ` (period ${s.period})` : ""}`, url: s.url,
        kind: "filing", access: "public", provenance: "sec-filing", publishedAt: s.filed, reviewed: true,
      };
      sourceById.set(id, src);
      sources.push(src);
    }
  }
  const mapSources = (ids: string[]) => [...new Set(ids.map((id) => sourceId.get(id)).filter((id): id is string => Boolean(id)))];

  // ---- facts: one per (metric, period, source) so Vidit's citation markers resolve
  const facts: FinancialFact[] = [];
  const factIds = new Map<string, string[]>();
  for (const [name, byPeriod] of Object.entries(m.metrics)) {
    for (const [period, v] of Object.entries(byPeriod)) {
      if (v.value === null || v.value === undefined) continue;
      const ids: string[] = [];
      for (const raw of v.sources.length ? v.sources : []) {
        const sid = sourceId.get(raw);
        const engineSource = m.sources.find((s) => s.id === raw);
        if (!sid || !engineSource) continue;
        const id = `engine:${name}:${period}:${raw}`;
        facts.push({
          id, concept: `engine.${name} = ${v.formula}`, value: v.value, unit: v.unit,
          end: periodEnd.get(period) ?? engineSource.period ?? "", form: engineSource.form, filed: engineSource.filed,
          accession: accessionFromUrl(engineSource.url) ?? raw, sourceId: sid,
        });
        ids.push(id);
      }
      factIds.set(`${name}|${period}`, ids);
    }
  }
  const idsFor = (name: string, period: string) => factIds.get(`${name}|${period}`) ?? [];

  // ---- metrics: headline fiscal year, app ids for the eight Vidit's page reads, engine.<name> for the rest
  const metrics: Metric[] = [];
  for (const [name, byPeriod] of Object.entries(m.metrics)) {
    const period = byPeriod[headline] ? headline : Object.keys(byPeriod).sort().at(-1);
    if (!period) continue;
    if (name === "maturities") continue;   // a schedule, not a single value (see debtMaturities)
    const v = byPeriod[period];
    const app = APP_IDS[name];
    const status = appStatus(v);
    const metric: Metric = {
      id: app?.id ?? `engine.${name}`,
      label: app?.label ?? LABELS[name] ?? name,
      period,
      value: status === "unavailable" ? null : displayValue(v),
      unit: displayUnit(v.unit),
      formula: readableFormula(v.formula),
      inputFactIds: idsFor(name, period),
      status,
      ...(status === "unavailable" ? { unavailableReason: v.reason ?? "Not reported in the 10-K." } : {}),
      ...(v.flags.length ? { note: v.flags.join(", ").replace(/_/g, " ") } : {}),
    };
    metrics.push(metric);
  }

  // ---- annual trends (10-K fiscal years shown in the memo columns)
  const rev = m.metrics.revenue ?? {};
  const ebitda = m.metrics.ebitda ?? {};
  const gm = m.metrics.gross_margin ?? {};
  const annualTrends: TrendPoint[] = columns.map((label, index) => {
    const prior = index > 0 ? columns[index - 1] : null;
    const e = ebitda[label]?.value ?? null;
    const ePrior = prior ? ebitda[prior]?.value ?? null : null;
    const yoy = m.series.annual_revenue?.find((p) => p.label === label)?.yoy ?? null;
    const margin = gm[label]?.value ?? null;
    return {
      period: label, end: periodEnd.get(label) ?? "",
      revenue: rev[label]?.value ?? null, ebitda: e,
      revenueYoY: yoy === null ? null : yoy * 100,
      ebitdaYoY: e !== null && ePrior !== null && ePrior !== 0 ? (e / ePrior - 1) * 100 : null,
      revenueFactIds: idsFor("revenue", label), ebitdaFactIds: idsFor("ebitda", label),
      grossProfit: typeof gm[label]?.inputs?.gross_profit === "number" ? gm[label].inputs.gross_profit as number : null,
      grossMargin: margin === null ? null : margin * 100,
      grossMarginBase: rev[label]?.value ?? null,
      grossProfitFactIds: idsFor("gross_margin", label),
      grossMarginBaseFactIds: idsFor("revenue", label),
    };
  });

  // ---- maturities into Vidit's maturity panel (scheduled principal, seniority per year not reported)
  let debtMaturities: DebtMaturitySchedule | undefined;
  const mat = (m.series.maturities ?? []).filter((b) => b.value !== null && b.status !== "unavailable");
  if (mat.length) {
    const matSources = mapSources(Object.values(m.metrics.maturities ?? {}).flatMap((v) => v.sources));
    const failed = m.checks.find((c) => c.name === "maturities_match_debt" && !c.passed);
    if (matSources.length) debtMaturities = {
      asOf: periodEnd.get(headline) ?? headline, currency: "USD", scale: "millions",
      basis: "Scheduled principal repayments reported in the 10-K (XBRL)", sourceId: matSources[0], reviewed: true,
      buckets: mat.map((b) => ({
        label: b.label, fiscalYear: /^FY(\d{4})$/.test(b.label) ? Number(b.label.slice(2)) : null,
        senior: null, junior: null, unclassified: (b.value as number) / 1e6,
      })),
      ...(failed ? { note: `Does not reconcile to total funded debt (${humanizeDetail(failed.detail)}).` } : {}),
    };
  }

  // ---- engine checks
  for (const c of m.checks.filter((check) => !check.passed)) {
    warnings.push(`Engine check failed: ${c.name.replace(/_/g, " ")} (${c.period}). ${humanizeDetail(c.detail)}`);
  }

  // ---- Saksham's filing excerpts -> sources for the narrative writer
  let excerptCount = 0;
  if (bundle.context?.filing_text?.length) {
    for (const e of bundle.context.filing_text) {
      const explains = [...new Set(e.supports.map((s) => SUPPORTS_TO_ENGINE[s]).filter((s): s is string => Boolean(s)))];
      const id = `ctx:${ticker}:${e.id}`;
      if (sourceById.has(id)) continue;
      const src: Source = {
        id, url: e.filing, kind: "filing", access: "public", provenance: "sec-filing", reviewed: false,
        title: `${ticker} ${e.form} ${e.section} excerpt: ${e.topic.replace(/_/g, " ")} (period ${e.period_end})`,
        note: `Verbatim ${e.form} excerpt. Explains: ${explains.map((x) => LABELS[x] ?? x).join(", ") || "context only"}. ${e.text}`.slice(0, 4000),
      };
      sourceById.set(id, src);
      sources.push(src);
      excerptCount += 1;
    }
  } else {
    const step = bundle.manifest?.steps?.context;
    warnings.push(`Filing excerpts (context.py) unavailable${step?.error ? `: ${step.error}` : "."} The narrative has no filing text to cite.`);
  }

  // ---- Dom's reputation output
  let reputation: EngineMemoExtras["reputation"] = null;
  if (bundle.reputation) {
    const r = bundle.reputation;
    let legalSourceId: string | null = null;
    if (r.reputation_flag?.link) {
      legalSourceId = `rep:${ticker}:item3`;
      const src: Source = { id: legalSourceId, title: `${ticker} latest 10-K, Item 3 Legal Proceedings`, url: r.reputation_flag.link,
        kind: "filing", access: "public", provenance: "sec-filing", reviewed: true };
      sourceById.set(legalSourceId, src);
      sources.push(src);
    }
    const headlines = (r.headlines ?? []).map((h, index) => {
      const id = `news:${ticker}:${index + 1}`;
      const src: Source = { id, title: h.title, url: h.url, kind: "public-news", access: "public", provenance: "publisher",
        publishedAt: h.date, reviewed: false };
      sourceById.set(id, src);
      sources.push(src);
      return { date: h.date, tag: h.tag, title: h.title, sourceId: id };
    });
    const summarized = !/^Not summarized/i.test(r.reputation_summary?.text ?? "") && Boolean(r.reputation_flag?.value);
    reputation = {
      level: r.reputation_flag?.value ?? null, summary: r.reputation_summary?.text ?? "", summarized,
      asOf: r.reputation_summary?.as_of ?? "", legalSourceId, headlines,
    };
    if (!summarized) warnings.push("Reputation flag not set: reputation.py ran without a Gemini summary (LLM_API_KEY not set or the model call failed). Headlines are shown unsummarized.");
  } else {
    const step = bundle.manifest?.steps?.reputation;
    warnings.push(`Reputation (reputation.py) unavailable${step?.error ? `: ${step.error}` : "."}`);
  }

  // ---- cross-check against Saksham's source_check.py (only when the pipeline ran it)
  for (const row of bundle.crossCheck?.rows.filter((r) => r.flag) ?? []) {
    warnings.push(`Cross-check: ${row.metric} at ${row.period_end} differs from source_check.py by ${row.diff_pct === null ? "n/a" : (row.diff_pct * 100).toFixed(1) + "%"}.`);
  }

  // ---- page 3 table and snapshot
  const cell = (name: string, period: string): CreditCell => {
    const v = m.metrics[name]?.[period];
    if (!v) return { period, value: null, unit: "USD", status: "unavailable", reason: "Not computed for this year.", flags: [], formula: "", sourceIds: [] };
    return { period, value: v.status === "unavailable" ? null : displayValue(v), unit: displayUnit(v.unit), status: v.status,
      reason: v.reason, flags: v.flags, formula: readableFormula(v.formula), sourceIds: mapSources(v.sources) };
  };
  const table: CreditRow[] = TABLE.filter(([name]) => m.metrics[name]).map(([name, group]) => ({
    key: name, label: LABELS[name] ?? name, group, cells: columns.map((p) => cell(name, p)),
  }));
  const snapshot = SNAPSHOT.filter((name) => m.metrics[name]).map((name) => {
    const byPeriod = m.metrics[name];
    const period = byPeriod[headline] ? headline : Object.keys(byPeriod).sort().at(-1)!;
    return { key: name, label: LABELS[name] ?? name, ...cell(name, period) };
  });
  let latestQuarter: EngineMemoExtras["latestQuarter"] = null;
  if (m.latest_10q && m.metrics.latest_quarter_revenue?.[m.latest_10q.quarter]) {
    const q = m.latest_10q;
    snapshot.unshift({ key: "latest_quarter_revenue", label: `Revenue, ${q.quarter} (10-Q)`, ...cell("latest_quarter_revenue", q.quarter) });
    const sid = accessionFromUrl(q.url);
    latestQuarter = { label: q.quarter, periodEnd: q.period_end, form: q.form, sourceId: sid ? `sec:${sid}` : "" };
    if (sid && !sourceById.has(`sec:${sid}`)) {
      const src: Source = { id: `sec:${sid}`, title: `${ticker} ${q.form} filed ${q.filed} (period ${q.period_end})`, url: q.url,
        kind: "filing", access: "public", provenance: "sec-filing", publishedAt: q.filed, reviewed: true };
      sourceById.set(src.id, src);
      sources.push(src);
    }
  }
  const debtComposition = (m.series.debt_composition ?? []).filter((y) => columns.includes(y.label)).map((y) => ({
    ...y, sourceIds: mapSources(Object.values(m.metrics.total_funded_debt ?? {}).length ? (m.metrics.total_funded_debt[y.label]?.sources ?? []) : []),
  }));

  const failedSteps = Object.entries(bundle.manifest?.steps ?? {}).filter(([, s]) => !s.ok).map(([name]) => name);

  return {
    company: { name: m.company.name, ticker, cik: m.company.cik, description: m.company.sic_description, kind: "public" },
    periodLabel: labels[headline] ?? headline,
    facts, metrics, annualTrends, quarterlyTrends: [], sources, debtMaturities, warnings,
    engine: {
      headline, columns, labels, table, snapshot, latestQuarter, debtComposition, checks: m.checks, reputation,
      excerptCount, crossCheck: bundle.crossCheck, pipeline: { createdAt: bundle.manifest?.created_at ?? "", failedSteps },
    },
  };
}
