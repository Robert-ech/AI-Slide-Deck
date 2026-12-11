// Reads a pipeline bundle (data/bundles/<TICKER>/) and converts it to Vidit's Memo shape.
// Daksh's engine replaces buildFinancials() as the source of every number; see docs/INTEGRATION.md.
import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import type {
  BundleManifest, ContextFile, CreditCell, CreditRow, CrossCheckFile, EngineDebtSegment, EngineMemoExtras, EngineMetricsFile,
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
  logo?: string | null;
  /** Set when an out-of-date bundle could not be rebuilt and was used anyway. */
  staleNote?: string;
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
  return normalizeBundle({
    ticker: t, dir: bundleDir, metrics, logo: readLogo(bundleDir),
    manifest: optional<BundleManifest>("manifest.json"),
    context: optional<ContextFile>("context.json"),
    reputation: optional<ReputationFile>("reputation.json"),
    crossCheck: optional<CrossCheckFile>("cross_check.json"),
  });
}

const LOGO_TYPES: Record<string, string> = { png: "image/png", jpg: "image/jpeg", gif: "image/gif", webp: "image/webp" };

/** logo.<ext> written by the pipeline's logo step, as a data: URI (at most 500 KB). */
function readLogo(bundleDir: string): string | null {
  for (const [ext, mime] of Object.entries(LOGO_TYPES)) {
    const file = path.join(bundleDir, `logo.${ext}`);
    if (!existsSync(file)) continue;
    const data = readFileSync(file);
    return data.length > 0 && data.length <= 500_000 ? `data:${mime};base64,${data.toString("base64")}` : null;
  }
  return null;
}

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const arr = <T>(x: unknown): T[] => (Array.isArray(x) ? x.filter((v) => v !== null && v !== undefined) as T[] : []);
const str = (x: unknown): string => (typeof x === "string" ? x : x === null || x === undefined ? "" : String(x));

/**
 * Fill defaults so partial or older files never crash the memo: a malformed optional file is dropped
 * (that section is then reported missing), and missing fields inside the engine output get empty values.
 */
export function normalizeBundle(b: EngineBundle): EngineBundle {
  const m = b.metrics;
  const metrics: EngineMetricsFile["metrics"] = {};
  for (const [name, byPeriod] of Object.entries(isObj(m.metrics) ? m.metrics : {})) {
    if (!isObj(byPeriod)) continue;
    metrics[name] = {};
    for (const [period, raw] of Object.entries(byPeriod)) {
      if (!isObj(raw)) continue;
      const v = raw as Partial<EngineMetricValue>;
      metrics[name][period] = {
        value: typeof v.value === "number" && Number.isFinite(v.value) ? v.value : null,
        unit: str(v.unit) || "usd", status: (str(v.status) || "unavailable") as EngineMetricValue["status"],
        formula: str(v.formula), inputs: isObj(v.inputs) ? v.inputs : {}, sources: arr<string>(v.sources).map(str),
        flags: arr<string>(v.flags).map(str), reason: v.reason === null || v.reason === undefined ? null : str(v.reason),
      };
    }
  }
  const series = isObj(m.series) ? m.series : {};
  const normSeries: EngineMetricsFile["series"] = {};
  for (const key of ["annual_revenue", "quarterly_revenue", "margin_trend", "leverage_by_year", "maturities", "working_capital_days", "debt_composition"] as const) {
    (normSeries as Record<string, unknown>)[key] = arr<Record<string, unknown>>(series[key]).filter(isObj);
  }
  normSeries.debt_composition = (normSeries.debt_composition ?? []).map((y) => ({
    ...y, label: str(y.label), status: str(y.status), reason: y.reason ? str(y.reason) : null,
    segments: arr<Record<string, unknown>>(y.segments).filter(isObj)
      .map((s) => ({ ...s, instruments: arr<Record<string, unknown>>(s.instruments).filter(isObj) })) as unknown as EngineDebtSegment[],
  }));
  const context = b.context && Array.isArray(b.context.filing_text)
    ? { ...b.context, filing_text: b.context.filing_text.filter(isObj).map((e) => ({
        ...e, id: str(e.id), topic: str(e.topic), supports: arr<string>(e.supports).map(str), form: str(e.form),
        period_end: str(e.period_end), filed: str(e.filed), section: str(e.section), filing: str(e.filing), text: str(e.text),
      })).filter((e) => e.id && e.text) }
    : null;
  const reputation = b.reputation && isObj(b.reputation)
    ? {
        reputation_flag: isObj(b.reputation.reputation_flag) ? b.reputation.reputation_flag : { unit: "label", period: "90d", value: null, link: "" },
        headlines: arr<ReputationFile["headlines"][number]>(b.reputation.headlines).filter(isObj)
          .map((h) => ({ date: str(h.date), tag: str(h.tag), title: str(h.title), url: str(h.url) })).filter((h) => h.title && h.url),
        reputation_summary: isObj(b.reputation.reputation_summary) ? b.reputation.reputation_summary : { text: "", as_of: "" },
      } as ReputationFile
    : null;
  if (reputation && !["Low", "Medium", "High"].includes(reputation.reputation_flag.value ?? "")) reputation.reputation_flag.value = null;
  const crossCheck = b.crossCheck && Array.isArray(b.crossCheck.rows) ? { ...b.crossCheck, rows: b.crossCheck.rows.filter(isObj) } : null;
  const manifest = b.manifest && isObj(b.manifest)
    ? { ...b.manifest, created_at: str(b.manifest.created_at),
        steps: Object.fromEntries(Object.entries(isObj(b.manifest.steps) ? b.manifest.steps : {}).filter(([, s]) => isObj(s))) as BundleManifest["steps"] }
    : null;
  return {
    ...b, manifest, context, reputation, crossCheck,
    metrics: {
      ...m, metrics, series: normSeries,
      sources: arr<Record<string, unknown>>(m.sources).filter(isObj).map((s) => ({ id: str(s.id), form: str(s.form), filed: str(s.filed), url: str(s.url), period: str(s.period) || undefined })),
      checks: arr<Record<string, unknown>>(m.checks).filter(isObj).map((c) => ({ name: str(c.name), period: str(c.period), passed: c.passed === true, detail: str(c.detail) })),
      periods: { headline: str(m.periods?.headline), columns: arr<string>(m.periods?.columns).map(str),
        labels: isObj(m.periods?.labels) ? m.periods.labels as Record<string, string> : {} },
      company: isObj(m.company) ? m.company : { ticker: b.ticker, name: b.ticker, cik: "" },
    },
  };
}

/** Runs `python3 pipeline/run.py TICKER` (local single-analyst app). */
export function runPipeline(ticker: string, root = process.cwd()): Promise<string> {
  const t = ticker.trim().toUpperCase();
  if (!TICKER.test(t)) return Promise.reject(new Error(`Invalid ticker: ${ticker}`));
  const python = process.env.PYTHON_BIN || "python3";
  const script = path.join(root, "pipeline", "run.py");
  const args = [script, t, ...(process.env.ENGINE_BUNDLES_DIR ? ["--bundles-dir", bundlesDir(root)] : [])];
  // run.py: 5 steps x 300 s each at most; leave headroom so a slow but healthy run is not killed.
  const timeout = Number(process.env.PIPELINE_TIMEOUT_MS || 30 * 60 * 1000);
  return new Promise((resolve, reject) => {
    // .env.local is the source of truth for the pipeline: this process holds a copy taken when the app started.
    const env = { ...process.env, PIPELINE_ENV_FILES_WIN: "1" };
    execFile(python, args, { cwd: root, timeout, maxBuffer: 8 * 1024 * 1024, env }, (error, stdout, stderr) => {
      if (error) {
        const tail = `${stdout}\n${stderr}`.trim().split("\n").slice(-6).join(" | ");
        reject(new Error(`Pipeline failed for ${t}: ${tail || error.message}`));
      } else resolve(stdout);
    });
  });
}

/** Must match PIPELINE_VERSION in pipeline/run.py. */
export const PIPELINE_VERSION = 6;

/** A bundle is rebuilt when an older pipeline made it, or when it is older than ENGINE_BUNDLE_MAX_AGE_HOURS (default 24). */
export function bundleIsStale(bundle: EngineBundle, now = Date.now()): boolean {
  const m = bundle.manifest;
  if (!m || (m.pipeline_version ?? 1) < PIPELINE_VERSION) return true;
  const built = Date.parse(m.created_at);
  const maxAgeHours = Number(process.env.ENGINE_BUNDLE_MAX_AGE_HOURS || 24);
  return !Number.isFinite(built) || now - built > maxAgeHours * 3600_000;
}

/** Load the bundle, running the pipeline first when it is missing, out of date, or a refresh is asked for. */
export async function getEngineBundle(ticker: string, options: { refresh?: boolean; root?: string } = {}): Promise<EngineBundle> {
  const root = options.root ?? process.cwd();
  const dir = bundlesDir(root);
  let bundle = options.refresh ? null : loadBundle(ticker, dir);
  if (bundle && process.env.ENGINE_AUTORUN !== "0" && bundleIsStale(bundle)) {
    const previous = bundle;
    try {
      await runPipeline(ticker, root);
      bundle = loadBundle(ticker, dir) ?? previous;
    } catch (error) {
      // Rebuild failed (offline, SEC down): keep the memo working on the existing data, and say so.
      bundle = { ...previous, staleNote: `Data from ${previous.manifest?.created_at || "an earlier run"} was used because refreshing failed: ${error instanceof Error ? error.message.slice(0, 200) : "unknown error"}` };
    }
    return bundle;
  }
  if (!bundle) {
    if (process.env.ENGINE_AUTORUN === "0") {
      throw new Error(`No engine bundle for ${ticker.toUpperCase()}. Run: python3 pipeline/run.py ${ticker.toUpperCase()}`);
    }
    await runPipeline(ticker, root);
    bundle = loadBundle(ticker, dir);
    if (!bundle) throw new Error(`The pipeline ran but wrote no metrics.json for ${ticker.toUpperCase()}. See data/bundles/${ticker.toUpperCase()}.failed.json.`);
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
  implied_interest_rate: "Implied interest rate", interest_expense: "Interest expense", cash_to_debt: "Cash / debt", cash: "Cash",
  current_ratio: "Current ratio", quick_ratio: "Quick ratio", dio: "Inventory days", dso: "Receivable days",
  dpo: "Payable days", ccc: "Cash conversion cycle", cfo: "Cash from operations", capex: "Capex", fcf: "Free cash flow",
  distributions: "Distributions", market_cap: "Market cap", enterprise_value: "Enterprise value", ev_to_ebitda: "EV / EBITDA",
};

/** Rows of the 3-fiscal-year table on page 3, in display order. */
const TABLE: [string, string][] = [
  ["revenue", "Growth"], ["revenue_yoy", "Growth"], ["ebitda", "Profitability"], ["ebitda_margin", "Profitability"],
  ["gross_margin", "Profitability"], ["operating_margin", "Profitability"], ["net_margin", "Profitability"],
  // gross / net leverage sit under the debt bars (no duplicate rows); interest coverage removed (Ashley, Meeting 6)
  ["total_funded_debt", "Leverage & coverage"], ["net_debt", "Leverage & coverage"], ["fccr", "Leverage & coverage"],
  ["cash", "Liquidity & cash flow"], ["current_ratio", "Liquidity & cash flow"], ["quick_ratio", "Liquidity & cash flow"],
  ["fcf", "Liquidity & cash flow"], ["distributions", "Liquidity & cash flow"],
  ["dso", "Working capital"], ["dio", "Working capital"], ["dpo", "Working capital"], ["ccc", "Working capital"],
];

/** Single values next to the table (the latest-quarter 10-Q revenue box is added first when present). */
// No FCCR reference level: the memo reports FCCR as data; covenant minimums are set per loan agreement.
const SNAPSHOT = ["market_cap", "enterprise_value", "ev_to_ebitda", "implied_interest_rate"];

/** Saksham's context.py `supports` names -> engine metric names (null: no engine metric yet). */
export const SUPPORTS_TO_ENGINE: Record<string, string | null> = {
  interest_expense: "interest_coverage", debt_rate_weighted: "implied_interest_rate", floating_rate_share: null,
  maturity_y1: "maturities", ltd_total: "total_funded_debt", fixed_charge_coverage_ratio: "fccr",
  net_debt_to_ebitda: "net_leverage", beta: null, annualized_volatility: null, customer_concentration: null,
  seasonality_peak_quarter_share: null, revenue_quarterly: "latest_quarter_revenue", cogs: "gross_margin",
  sga: "operating_margin", da: "ebitda", ebitda: "ebitda", ebitda_margin: "ebitda_margin", gross_margin: "gross_margin",
  operating_margin: "operating_margin", cfo: "cfo", capex: "capex", dividends: "distributions", buybacks: "distributions",
  debt_repaid: "total_funded_debt", debt_issued: "total_funded_debt", net_interest_nonoperating: "interest_coverage",
  income_tax_expense: null,   // FCCR deducts taxes only if Ashley says so (engine config fccr_deduct_taxes, now off)
  pretax_income: "net_margin", net_income: "net_margin", cash: "cash", st_investments: "net_debt",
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
  if (v.status !== "ok" && v.status !== "estimated") return "unavailable";   // unavailable, not_meaningful, not_applicable
  if (v.value === null) return "unavailable";
  if (v.status === "estimated") return "estimated";
  return v.formula.startsWith("reported") ? "reported" : "calculated";
}

function readableFormula(formula: string): string {
  return formula.replace(/_/g, " ").replace(/\bda\b/g, "D&A");
}

function shortSection(section: string): string {
  const m = /^(item\s*\d+[AB]?|note\s*\d+)/i.exec(section.trim());
  return m ? ` ${m[1]}` : "";
}

function fySortKey(label: string): string {
  const m = /^FY(\d{4})$/.exec(label);
  return m ? m[1] : label;
}

// ---------------------------------------------------------------- conversion

export type MemoParts = {
  company: { name: string; ticker: string; cik: string; description?: string; descriptionSourceId?: string; industry?: string; sic?: string; kind: "public" };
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

export function bundleToMemoParts(input: EngineBundle): MemoParts {
  const bundle = normalizeBundle(input);   // idempotent; also covers callers that build a bundle by hand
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

  // Interest expense in $ (the engine's numerator for the implied rate), so the debt service line states what is paid.
  for (const [period, v] of Object.entries(m.metrics.implied_interest_rate ?? {})) {
    const interest = v.inputs?.interest;
    if (typeof interest !== "number" || !Number.isFinite(interest)) continue;
    (m.metrics.interest_expense ??= {})[period] = { value: interest, unit: "usd", status: v.status, formula: "interest expense (reported)",
      inputs: {}, sources: v.sources, flags: [], reason: null };
  }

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
    if (name === "fccr_reference") continue;   // a configured benchmark, not company data: not shown, not given to the writer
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
      ...(status === "unavailable" ? { unavailableReason: v.reason ?? (v.status === "not_meaningful" ? "Not meaningful." : "Not reported in the 10-K.") } : {}),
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
      // Same rule as the engine: growth is not meaningful when the prior year is zero or negative.
      ebitdaYoY: e !== null && ePrior !== null && ePrior > 0 ? (e / ePrior - 1) * 100 : null,
      revenueFactIds: idsFor("revenue", label), ebitdaFactIds: idsFor("ebitda", label),
      grossProfit: typeof gm[label]?.inputs?.gross === "number" ? gm[label].inputs.gross as number : null,
      grossMargin: margin === null ? null : margin * 100,
      grossMarginBase: rev[label]?.value ?? null,
      grossProfitFactIds: idsFor("gross_margin", label),
      grossMarginBaseFactIds: idsFor("revenue", label),
    };
  });

  // ---- quarterly revenue (chart beside the performance narrative on page 2)
  const quarterlyTrends: TrendPoint[] = (m.series.quarterly_revenue ?? []).filter((q) => q.period_end).map((q) => ({
    period: q.label, end: q.period_end as string,
    revenue: q.status === "unavailable" ? null : q.value, ebitda: null, revenueYoY: null, ebitdaYoY: null,
    revenueFactIds: idsFor("quarterly_revenue", q.label), ebitdaFactIds: [],
  }));

  // ---- maturities into Vidit's maturity panel (scheduled principal, seniority per year not reported)
  let debtMaturities: DebtMaturitySchedule | undefined;
  const mat = (m.series.maturities ?? []).filter((b) => b.value !== null && b.status !== "unavailable");
  if (mat.length) {
    const matSources = mapSources(Object.values(m.metrics.maturities ?? {}).flatMap((v) => v.sources));
    const failed = m.checks.find((c) => c.name === "maturities_match_debt" && !c.passed);
    // Seniority per year is not reported, so every bucket is unclassified unless the 10-K says all of it ranks the same,
    // and nothing in its debt note is subordinated. Either the note says its debt is senior unsecured (Microsoft: "Debt in
    // the table above is comprised of senior unsecured obligations"), or it says its notes are (Alphabet) and that year's
    // long-term debt split holds notes only. Otherwise the bars stay unclassified.
    const asOf = periodEnd.get(headline) ?? headline;
    const debtNote = bundle.context?.filing_text?.find((e) => e.topic === "debt_note" && e.form === "10-K" && e.period_end === asOf);
    const split = (m.series.debt_composition ?? []).find((y) => y.label === headline);
    const longTermBlocks = split?.segments.filter((seg) => !seg.kind) ?? [];
    const notesOnly = split?.status === "ok" && longTermBlocks.length > 0
      && longTermBlocks.every((seg) => seg.instruments.length > 0 && seg.instruments.every((i) => /notes?member$/i.test(i.member ?? "")));
    const seniorStatement = debtNote && !/subordinat|junior/i.test(debtNote.text)
      ? /(?:^|[.;]\s+)(?:the |all (?:of )?(?:our |the )?|our )?(?:outstanding )?(notes|debt)(?: in the tables? above| outstanding)? (?:are|is) (?:comprised of |composed of |all )?(?:our )?(?:general )?senior,? unsecured obligations/i.exec(debtNote.text)
      : null;
    const seniorOf = seniorStatement?.[1].toLowerCase();
    const allSenior = seniorOf === "debt" || (seniorOf === "notes" && notesOnly);
    if (matSources.length) debtMaturities = {
      asOf, currency: "USD", scale: "millions",
      basis: "Scheduled principal repayments reported in the 10-K (XBRL)", sourceId: matSources[0], reviewed: true,
      buckets: mat.map((b) => ({
        label: b.label, fiscalYear: /^FY(\d{4})$/.test(b.label) ? Number(b.label.slice(2)) : null,
        senior: allSenior ? (b.value as number) / 1e6 : null, junior: null,
        unclassified: allSenior ? null : (b.value as number) / 1e6,
      })),
      ...(allSenior ? { seniorityNote: `Shown as senior: the 10-K states ${seniorOf === "debt" ? "its long-term debt is" : "all notes are"} senior unsecured obligations ranking equally.`,
        senioritySourceId: `ctx:${ticker}:${debtNote!.id}` } : {}),
      ...(failed ? { note: `Does not reconcile to long-term debt (${humanizeDetail(failed.detail)}).` } : {}),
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
        ...(e.filed ? { publishedAt: e.filed } : {}),
        // Short title ("YETI 10-K Item 7 excerpt: ..."): the page-2 source register lists one line per cited excerpt.
        title: `${ticker} ${e.form}${shortSection(e.section)} excerpt: ${e.topic.replace(/_/g, " ")} (${e.period_end})`,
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
      // "team1" = the data team's evidence (Dom), so Vidit's source-review toggle and PATCH route accept it.
      const src: Source = { id, title: h.title, url: h.url, kind: "public-news", access: "public", provenance: "team1",
        publishedAt: h.date, reviewed: false };
      sourceById.set(id, src);
      sources.push(src);
      return { date: h.date, tag: h.tag, title: h.title, sourceId: id };
    });
    const summarized = !/^Not summarized/i.test(r.reputation_summary?.text ?? "") && Boolean(r.reputation_flag?.value);
    reputation = {
      level: r.reputation_flag?.value ?? null, summary: r.reputation_summary?.text ?? "", summarized,
      sentiment: ["Positive", "Neutral", "Mixed", "Negative"].includes(r.reputation_summary?.sentiment ?? "") ? r.reputation_summary.sentiment : null,
      asOf: r.reputation_summary?.as_of ?? "", legalSourceId, headlines,
    };
    if (!summarized) warnings.push("Reputation flag not set: reputation.py ran without a Gemini summary (LLM_API_KEY not set or the model call failed). Headlines are shown unsummarized.");
  } else {
    const step = bundle.manifest?.steps?.reputation;
    warnings.push(`Reputation (reputation.py) unavailable${step?.error ? `: ${step.error}` : "."}`);
  }

  // ---- cross-check against Saksham's source_check.py (only when the pipeline ran it)
  for (const row of bundle.crossCheck?.rows.filter((r) => r.flag && r.flag !== "ok") ?? []) {
    warnings.push(row.flag === "diff"
      ? `Cross-check: ${row.metric} at ${row.period_end} differs from source_check.py by ${row.diff_pct === null ? "n/a" : (row.diff_pct * 100).toFixed(1) + "%"}.`
      : `Cross-check: ${row.metric} at ${row.period_end} is ${row.flag === "missing_engine" ? "missing from the engine" : "missing from source_check.py"}.`);
  }

  // ---- page 3 table and snapshot
  const cell = (name: string, period: string): CreditCell => {
    const v = m.metrics[name]?.[period];
    if (!v) return { period, value: null, unit: "USD", status: "unavailable", reason: "Not computed for this year.", flags: [], formula: "", sourceIds: [] };
    return { period, value: v.status === "ok" || v.status === "estimated" ? displayValue(v) : null, unit: displayUnit(v.unit), status: v.status,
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
  // Leverage multiples go under each year's debt bar (Ashley, Meeting 6: both leverages per fiscal year, under the bars)
  const multiple = (name: string, label: string) => {
    const v = m.metrics[name]?.[label];
    return v && typeof v.value === "number" && v.status !== "unavailable" && v.status !== "not_meaningful"
      ? { value: v.value, estimated: v.status === "estimated" } : null;
  };
  const debtComposition = (m.series.debt_composition ?? []).filter((y) => columns.includes(y.label)).map((y) => ({
    ...y, sourceIds: mapSources(Object.values(m.metrics.total_funded_debt ?? {}).length ? (m.metrics.total_funded_debt[y.label]?.sources ?? []) : []),
    leverage: { gross: multiple("gross_leverage", y.label), net: multiple("net_leverage", y.label),
                sourceIds: mapSources([...(m.metrics.gross_leverage?.[y.label]?.sources ?? []), ...(m.metrics.net_leverage?.[y.label]?.sources ?? [])]) },
  }));

  const overviewSourceId = [`ctx:${ticker}:business_overview_10-k`, `ctx:${ticker}:business_overview_10-q`].find((id) => sourceById.has(id));
  const failedSteps = Object.entries(bundle.manifest?.steps ?? {}).filter(([, s]) => !s.ok).map(([name]) => name);
  if (input.staleNote) warnings.unshift(input.staleNote);

  return {
    company: {
      name: m.company.name, ticker, cik: m.company.cik, kind: "public",
      // What the company does: opening sentences of the 10-K business overview (context.py), else the SIC label.
      description: bundle.context?.company?.description || m.company.sic_description,
      ...(bundle.context?.company?.description && overviewSourceId ? { descriptionSourceId: overviewSourceId } : {}),
      // SEC industry classification (EDGAR submissions); NAICS is not published by the SEC.
      ...(m.company.sic_description ? { industry: m.company.sic_description } : {}),
      ...(m.company.sic ? { sic: m.company.sic } : {}),
    },
    periodLabel: labels[headline] ?? headline,
    facts, metrics, annualTrends, quarterlyTrends, sources, debtMaturities, warnings,
    engine: {
      headline, columns, labels, table, snapshot, latestQuarter, debtComposition, checks: m.checks, reputation,
      excerptCount, crossCheck: bundle.crossCheck,
      logo: typeof bundle.logo === "string" && /^data:image\/(png|jpeg|gif|webp);base64,/.test(bundle.logo) ? bundle.logo : null,
      pipeline: { createdAt: bundle.manifest?.created_at ?? "", failedSteps },
    },
  };
}
