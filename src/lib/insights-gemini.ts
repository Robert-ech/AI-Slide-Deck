// Local integration (docs/INTEGRATION.md): narrative drafting with Gemini through its OpenAI-compatible API,
// used only when OPENAI_API_KEY is not set and LLM_API_KEY is (the same settings Dom's reputation.py uses).
// Follows Vidit's rules in insights.ts: public evidence only, every insight cites a supplied source id,
// no causal claim unless a source states it, estimates are not covenant measures.
// One call fills each memo section (lending view, performance, credit, growth, industry). Figures that must be
// exact (revenue bridge, margin moves, EBITDA / FCF, interest paid) are written by code; the model adds the reasons.
import OpenAI from "openai";
import { z } from "zod";
import type { CreditRow } from "./engine-types";
import type { Insight, Metric, Source, TrendPoint } from "./types";

const Cited = z.object({ text: z.string(), evidenceIds: z.array(z.string()) });
const InsightSchema = z.object({
  lendingView: Cited.nullish(),
  revenueDrivers: Cited.nullish(),
  marginDrivers: Cited.nullish(),
  cashDrivers: Cited.nullish(),
  workingCapitalDrivers: Cited.nullish(),
  debtTerms: Cited.nullish(),
  creditRating: Cited.nullish(),
  insights: z.array(z.object({
    kind: z.enum(["performance", "credit", "growth", "risk", "context", "industry"]),
    text: z.string(),
    evidenceIds: z.array(z.string()),
  })),
});

const SYSTEM = [
  "You write the narrative sections of a banker-style credit memo, using ONLY the supplied PUBLIC evidence.",
  "Fill these fields:",
  "'lendingView': two sentences, at most 45 words. First: what the credit case rests on, naming 2-3 strengths with figures copied exactly from keyFigures (e.g. 'The credit case rests on 4.7% revenue growth, 1.0x gross leverage and $14.9B of free cash flow.'). Second: 'The key tests are whether <A> and whether <B>.', drawn from the key risks, the maturity profile, cash conversion or payouts. No approve / decline wording. Cite the 10-K and the most relevant excerpt.",
  "'revenueDrivers': at most 25 words naming the largest drivers of the latest fiscal-year revenue change shown in revenueBridge, from the results_of_operations excerpts: segments, regions or business lines first, then the underlying reasons (e.g. 'Google Services +$37.8B and Google Cloud +$15.5B, on search, YouTube ads and AI infrastructure demand' or 'higher U.S. and international comparable sales from more transactions and larger tickets'). Begin with the drivers themselves; do NOT write 'revenue increased', the total, or the total change (the memo prints those). Give a driver a $ or % amount only when the filing states that amount for the change, and never list a sub-total that overlaps others (a product-family total inside a segment, total company growth) as if it were an additive driver. Null if no excerpt explains the change.",
  "'marginDrivers': at most 25 words on why the margins in marginMoves changed, from the operating_costs and results_of_operations excerpts (e.g. 'mix shift to higher-margin advertising and membership income, offset by higher liability claims and a PhonePe share-based compensation charge'). Do NOT restate the margins or their changes (the memo prints those). Null if no excerpt explains them.",
  "'cashDrivers': at most 25 words on why operating cash flow, capital expenditures and shareholder distributions in cashMoves changed, from the cash_flows excerpts (e.g. 'higher operating income and lower cash taxes, partly offset by higher capex for supply-chain automation and larger buybacks'). Do NOT restate EBITDA, FCF or distribution amounts (the memo prints those). Null if no excerpt explains them.",
  "'workingCapitalDrivers': at most 25 words on seasonality and working capital: which quarter peaks and why, and any stated inventory build or payables / receivables timing, from the customers_and_seasonality, cash_flows and liquidity_and_capital excerpts (e.g. 'the fourth quarter, including the holiday season, is the largest by sales'), adding an inventory or payables point only if the excerpt states one. Do NOT restate the days figures in workingCapitalMoves (the memo prints those). State only what the excerpt says; no vague endings like 'timing shifts' or 'working capital shifts'. Null if no excerpt covers it.",
  "'debtTerms': only when a debt_note excerpt is supplied: at most 25 words, in your own words as short lower-case clauses separated by semicolons, covering what the note states about seniority (senior / subordinated, unsecured / secured), the borrower or guarantors, committed credit lines and how much is undrawn, and financial covenants (e.g. 'senior unsecured notes; $15.0B committed lines, all undrawn; no financial covenants restricting dividends'). Never quote the filing's sentences. Leave out any item the note does not state; never write 'not mentioned' or 'not disclosed'. No interest amounts or rates (the memo prints those). Cite the debt_note excerpt. Null otherwise.",
  "'creditRating': only when a credit_ratings excerpt is supplied: from the most recent one (10-Q over 10-K), each agency's long-term rating (corporate / issuer, else senior unsecured; not commercial paper) and the outlook if stated, then the as-of date, as 'S&P AA · Moody's Aa2 · Fitch AA (long-term debt, as of October 31, 2026)'. Copy each grade exactly as the excerpt writes it. Cite that excerpt. Null otherwise.",
  "'insights': short items tagged with the memo section they belong to:",
  "'performance' (0-1 item): if a 10-Q results excerpt is supplied, one sentence on the latest quarter's revenue and why it moved.",
  "'credit' (exactly 1 item): 'Watch: <main risks>. Offsets: <what mitigates them>.' from the key_risks, liquidity_and_capital and market_risk excerpts and the leverage and cash metrics.",
  "'growth' (exactly 2 items when a strategy_and_outlook or recent_developments excerpt is supplied, otherwise 0-1): two different growth initiatives, investments, deals or events from those excerpts, each tied to the figures it affects; prefer dated events from recent_developments for one of them. Not cash-flow commentary, dividends or share buybacks. State the effect only when the source states it; no vague endings like 'impacting segment allocations' or 'affecting capital expenditures'.",
  "'industry' (exactly 1 item): the market the company sells into, its main segments or geographies, and its competitive position, from the competition, segments_and_geography and business_overview excerpts.",
  "Each insight text is at most 40 words. Write money as $1.87B or $73.8M and percentages with at most one decimal (2.1%, 16%); never write full digit strings like $1,868,494,000. Use only figures that appear in keyFigures, the supplied metrics or the cited sources.",
  "Cite at most 2 source ids per text, choosing the most specific ones. Sources of kind 'filing' with a note are verbatim 10-K/10-Q excerpts; the excerpt topic is in the title and the note says which metrics it explains.",
  "Sources of kind 'public-news' are recent headlines; use them only for context or risk, never as proof of a financial figure.",
  "Do not mention interest coverage (EBITDA / interest); the memo reports leverage instead.",
  "Never infer a causal driver or a dollar amount unless a source states it. Do not make an underwriting decision or a pass/fail judgment. Skip an item rather than guess.",
  "Every text must cite at least one source id from the supplied list, copied exactly as given.",
  "Reply with JSON only: {\"lendingView\": C|null, \"revenueDrivers\": C|null, \"marginDrivers\": C|null, \"cashDrivers\": C|null, \"workingCapitalDrivers\": C|null, \"debtTerms\": C|null, \"creditRating\": C|null, \"insights\": [{\"kind\": \"performance\"|\"credit\"|\"growth\"|\"industry\", \"text\": string, \"evidenceIds\": [string]}]} where C is {\"text\": string, \"evidenceIds\": [string]}.",
].join(" ");

type ChatClient = { chat: { completions: { create: (body: Record<string, unknown>) => Promise<{ choices: { message: { content: string | null } }[] }> } } };

export type GeminiDraftInput = {
  metrics: Metric[];
  sources: Source[];
  annual: TrendPoint[];
  factSource: Map<string, string>;
  /** Engine year-by-year table (page 3); gives prior-year margins, FCF and distributions. */
  table?: CreditRow[];
};

function evidenceFor(metric: Metric | undefined, factSource: Map<string, string>): string[] {
  if (!metric) return [];
  return [...new Set(metric.inputFactIds.map((id) => factSource.get(id)).filter((id): id is string => Boolean(id)))];
}

const fmt = (v: number) => (Math.abs(v) >= 1e9 ? `$${(v / 1e9).toFixed(1)}B` : `$${(v / 1e6).toFixed(1)}M`);
const signed = (v: number, f: (x: number) => string) => `${v >= 0 ? "+" : "−"}${f(Math.abs(v))}`;

/** Prior and latest fiscal-year revenue with fixed labels: "FY2024 $350.0B → FY2025 $402.8B (+$52.8B, 15.1%)". */
export function revenueBridge(annual: TrendPoint[]): string | null {
  const years = annual.filter((p) => p.revenue !== null);
  const [a, b] = [years.at(-2), years.at(-1)];
  if (!a || !b || a.revenue === null || b.revenue === null || a.revenue === 0) return null;
  const d = b.revenue - a.revenue;
  return `${a.period} ${fmt(a.revenue)} → ${b.period} ${fmt(b.revenue)} (${d >= 0 ? "+" : "−"}${fmt(Math.abs(d))}, ${(d / a.revenue * 100).toFixed(1)}%)`;
}

/** Interest paid and implied rate from the engine: "Debt service: $2.3B interest in FY2026 (5.5% implied rate)". */
export function debtService(metrics: Metric[]): string | null {
  const interest = metrics.find((m) => m.id === "engine.interest_expense");
  const rate = metrics.find((m) => m.id === "engine.implied_interest_rate");
  if (interest?.value == null) return null;
  return `Debt service: ${fmt(interest.value)} interest in ${interest.period}${rate?.value != null ? ` (${rate.value.toFixed(1)}% implied rate)` : ""}`;
}

type Moves = { text: string; sourceIds: string[] };
/** Latest and prior-year cells of a table row (value may be null). */
function lastTwo(table: CreditRow[] | undefined, key: string) {
  const cells = table?.find((r) => r.key === key)?.cells ?? [];
  return { prior: cells.at(-2), latest: cells.at(-1) };
}

/** "Margins FY2026: gross 24.2% (+8bp), operating 4.2% (−13bp), EBITDA 6.2% (−4bp)". */
export function marginMoves(table: CreditRow[] | undefined): Moves | null {
  const parts: string[] = []; const ids: string[] = [];
  let period = "";
  for (const [key, label] of [["gross_margin", "gross"], ["operating_margin", "operating"], ["ebitda_margin", "EBITDA"]] as const) {
    const { prior, latest } = lastTwo(table, key);
    if (latest?.value == null) continue;
    period = latest.period;
    const bp = prior?.value != null ? Math.round((latest.value - prior.value) * 100) : null;
    parts.push(`${label} ${latest.value.toFixed(1)}%${bp !== null ? ` (${bp >= 0 ? "+" : "−"}${Math.abs(bp)}bp)` : ""}`);
    ids.push(...latest.sourceIds);
  }
  return parts.length ? { text: `Margins ${period}: ${parts.join(", ")}`, sourceIds: [...new Set(ids)] } : null;
}

/** "EBITDA / FCF FY2026: EBITDA $44.0B (+$1.7B); FCF $14.9B (+$2.3B); distributions $15.6B, 105% of FCF". */
export function cashMoves(table: CreditRow[] | undefined): Moves | null {
  const e = lastTwo(table, "ebitda"), f = lastTwo(table, "fcf"), d = lastTwo(table, "distributions");
  const parts: string[] = []; const ids: string[] = [];
  const withChange = (label: string, c: ReturnType<typeof lastTwo>) => {
    if (c.latest?.value == null) return;
    parts.push(`${label} ${fmt(c.latest.value)}${c.prior?.value != null ? ` (${signed(c.latest.value - c.prior.value, fmt)})` : ""}`);
    ids.push(...c.latest.sourceIds);
  };
  withChange("EBITDA", e); withChange("FCF", f);
  if (d.latest?.value != null) {
    const share = f.latest?.value && f.latest.value > 0 ? `, ${Math.round(d.latest.value / f.latest.value * 100)}% of FCF` : "";
    parts.push(`distributions ${fmt(d.latest.value)}${share}`); ids.push(...d.latest.sourceIds);
  }
  const period = e.latest?.period ?? f.latest?.period ?? "";
  return parts.length ? { text: `EBITDA / FCF ${period}: ${parts.join("; ")}`, sourceIds: [...new Set(ids)] } : null;
}

/** "Working capital FY2026: inventory 40.1 days (−0.1), receivables 5.8 (+0.4), payables 43.0 (+1.1); cash conversion cycle 2.9 days (−0.9)". */
export function workingCapitalMoves(table: CreditRow[] | undefined): Moves | null {
  const parts: string[] = []; const ids: string[] = [];
  let period = "";
  const days = (v: number) => v.toFixed(1).replace(/^-/, "−");
  for (const [key, label] of [["dio", "inventory"], ["dso", "receivables"], ["dpo", "payables"]] as const) {
    const { prior, latest } = lastTwo(table, key);
    if (latest?.value == null) continue;
    period = latest.period;
    parts.push(`${label} ${days(latest.value)}${parts.length ? "" : " days"}${prior?.value != null ? ` (${signed(latest.value - prior.value, days)})` : ""}`);
    ids.push(...latest.sourceIds);
  }
  if (!parts.length) return null;
  const c = lastTwo(table, "ccc");
  const ccc = c.latest?.value != null ? `; cash conversion cycle ${days(c.latest.value)} days${c.prior?.value != null ? ` (${signed(c.latest.value - c.prior.value, days)})` : ""}` : "";
  if (c.latest?.value != null) ids.push(...c.latest.sourceIds);
  return { text: `Working capital ${period}: ${parts.join(", ")}${ccc}`, sourceIds: [...new Set(ids)] };
}

/** Pre-formatted figures the lending view may quote, so its numbers match the memo. */
export function keyFigures(metrics: Metric[], table: CreditRow[] | undefined, bridge: string | null): string[] {
  const out: string[] = [];
  const m = (id: string) => metrics.find((x) => x.id === id && x.value !== null);
  const g = m("revenue-growth"); if (g) out.push(`${g.value!.toFixed(1)}% revenue growth (${g.period})`);
  const c = m("engine.revenue_cagr_3y"); if (c) out.push(`${c.value!.toFixed(1)}% 3-year revenue CAGR`);
  const em = m("engine.ebitda_margin"); if (em) out.push(`${em.value!.toFixed(1)}% EBITDA margin`);
  const gl = m("leverage"); if (gl) out.push(`${gl.value!.toFixed(1)}x gross leverage`);
  const nl = m("engine.net_leverage"); if (nl) out.push(`${nl.value!.toFixed(1)}x net leverage`);
  const fc = m("engine.fcf"); if (fc) out.push(`${fmt(fc.value!)} of free cash flow`);
  const ca = m("cash"); if (ca) out.push(`${fmt(ca.value!)} of cash`);
  const de = m("debt"); if (de) out.push(`${fmt(de.value!)} of total debt`);
  const lm = m("engine.largest_maturity"); if (lm) out.push(`${fmt(lm.value!)} largest single maturity`);
  const pw = m("engine.peak_2y_window_share"); if (pw) out.push(`${pw.value!.toFixed(0)}% of debt due in the heaviest 2-year window`);
  const fr = m("fccr"); if (fr) out.push(`${fr.value!.toFixed(1)}x fixed charge coverage${fr.status === "estimated" ? " (estimated)" : ""}`);
  const cash = cashMoves(table); if (cash) out.push(cash.text);
  if (bridge) out.push(bridge);
  return out;
}

/** Numbers in model text must appear in the given figures or cited sources; otherwise the text is dropped. */
export function numbersTraceable(text: string, allowed: string): boolean {
  const nums = text.match(/\d+(?:[.,]\d+)*/g) ?? [];
  const pool = allowed.replace(/,/g, "");
  return nums.every((n) => pool.includes(n.replace(/,/g, "")));
}

const GRADE_RE = /(?<![\w-])(?:AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|Aaa|Aa[123]|A[123]|Baa[123]|Ba[123]|B[123]|Caa[123])(?![\w+-])/g;

/** Every rating grade in the text must appear as a grade in the cited excerpt; at least one grade required. */
export function gradesTraceable(text: string, source: string): boolean {
  const inText = text.match(GRADE_RE) ?? [];
  const inSource = new Set(source.match(GRADE_RE) ?? []);
  return inText.length > 0 && inText.every((g) => inSource.has(g));
}

export function geminiConfigured(): boolean {
  return !process.env.OPENAI_API_KEY && Boolean(process.env.LLM_API_KEY);
}

/** Returns cited insights, or throws (the caller falls back to Vidit's local observations). */
export async function draftInsightsWithGemini(input: GeminiDraftInput, client?: ChatClient): Promise<Insight[]> {
  const publicSources = input.sources.filter((source) => source.access === "public");
  const allowedIds = new Set(publicSources.map((source) => source.id));
  const metrics = input.metrics.filter((m) => m.value !== null).map((metric) => ({
    id: metric.id, label: metric.label, period: metric.period, value: metric.value, unit: metric.unit,
    formula: metric.formula, status: metric.status, evidenceIds: evidenceFor(metric, input.factSource),
  }));
  const bridge = revenueBridge(input.annual);
  const service = debtService(input.metrics);
  const margins = marginMoves(input.table);
  const cash = cashMoves(input.table);
  const wc = workingCapitalMoves(input.table);
  const figures = keyFigures(input.metrics, input.table, bridge);
  const llm: ChatClient = client ?? new OpenAI({
    apiKey: process.env.LLM_API_KEY, baseURL: process.env.LLM_BASE_URL || undefined, timeout: 90_000, maxRetries: 2,
  }) as unknown as ChatClient;
  const response = await llm.chat.completions.create({
    model: process.env.LLM_MODEL || "gemini-3.5-flash-lite",
    temperature: 0.2,
    response_format: { type: "json_object" },
    messages: [
      { role: "system", content: SYSTEM },
      { role: "user", content: JSON.stringify({
        keyFigures: figures, revenueBridge: bridge, marginMoves: margins?.text ?? null, cashMoves: cash?.text ?? null, workingCapitalMoves: wc?.text ?? null,
        metrics, annualTrends: input.annual,
        sources: publicSources.map(({ id, title, kind, url, publishedAt, note }) => ({ id, title, kind, url, publishedAt, note })),
      }) },
    ],
  });
  const raw = response.choices[0]?.message?.content ?? "";
  const json = raw.trim().replace(/^```(?:json)?\s*/i, "").replace(/```$/, "");
  const parsed = InsightSchema.parse(JSON.parse(json));

  // Only citations that resolve to supplied public sources survive; uncited text is dropped.
  const cite = (ids: string[]) => [...new Set(ids.map((id) => id.replace(/^\[|\]$/g, "").trim()))].filter((id) => allowedIds.has(id));
  const item = (kind: Insight["kind"], text: string, ids: string[]): Insight =>
    ({ id: crypto.randomUUID(), kind, text: text.trim(), evidenceIds: cite(ids).slice(0, 2), reviewed: false });
  const clause = (t: string) => t.trim().replace(/^[;:,.\s]+/, "").replace(/\.$/, "");
  // "Net sales increased $31.9B or 4.7% primarily due to X" -> "X": the bridge already states the total change.
  const driversOnly = (t: string) => clause(t)
    .replace(/^(?:total\s+)?(?:net\s+)?(?:revenues?|sales|net sales)\s+(?:increased|grew|rose|decreased|declined|fell)\b[^,;]*?\b(?:primarily\s+|mainly\s+|largely\s+)?(?:due to|driven by|reflecting|from|on)\s+/i, "");
  const lowerFirst = (t: string) => t.charAt(0).toLowerCase() + t.slice(1);
  const noteOf = (ids: string[]) => cite(ids).map((id) => publicSources.find((s) => s.id === id)?.note ?? "").join(" ");
  // A model field counts only with a resolvable citation and numbers traceable to the figures or its sources.
  const usable = (c: z.infer<typeof Cited> | null | undefined, extra = "") =>
    c && c.text.trim() && cite(c.evidenceIds).length && numbersTraceable(c.text, `${figures.join(" ")} ${extra} ${noteOf(c.evidenceIds)}`) ? c : null;

  // Code-written lines; the model supplies only the reasons after the colon / semicolon.
  const lending = usable(parsed.lendingView);
  const drivers = usable(parsed.revenueDrivers, bridge ?? "");
  const marginWhy = usable(parsed.marginDrivers, margins?.text ?? "");
  const cashWhy = usable(parsed.cashDrivers, cash?.text ?? "");
  const wcWhy = usable(parsed.workingCapitalDrivers, wc?.text ?? "");
  const terms = usable(parsed.debtTerms);
  const rating = usable(parsed.creditRating);
  const ratingItem = rating && gradesTraceable(rating.text, noteOf(rating.evidenceIds)) ? item("rating", rating.text, rating.evidenceIds) : null;
  const revenueIds = evidenceFor(input.metrics.find((m) => m.id === "revenue"), input.factSource);
  const interestIds = evidenceFor(input.metrics.find((m) => m.id === "engine.interest_expense"), input.factSource);
  const lendingItem = lending ? item("lending", lending.text, lending.evidenceIds) : null;
  const bridgeItem = bridge && drivers ? item("performance", `${bridge}: ${driversOnly(drivers.text)}.`, [...drivers.evidenceIds, ...revenueIds]) : null;
  const marginItem = margins && marginWhy ? item("performance", `${margins.text}; ${lowerFirst(clause(marginWhy.text))}.`, [...marginWhy.evidenceIds, ...margins.sourceIds]) : null;
  const cashItem = cash ? item("credit", cashWhy ? `${cash.text}; ${lowerFirst(clause(cashWhy.text))}.` : `${cash.text}.`, [...(cashWhy?.evidenceIds ?? []), ...cash.sourceIds]) : null;
  const wcItem = wc ? item("credit", wcWhy ? `${wc.text}; ${lowerFirst(clause(wcWhy.text))}.` : `${wc.text}.`, [...(wcWhy?.evidenceIds ?? []), ...wc.sourceIds]) : null;
  const serviceItem = service ? item("credit", terms ? `${service}; ${lowerFirst(clause(terms.text))}.` : `${service}.`, [...(terms?.evidenceIds ?? []), ...interestIds]) : null;

  // Section caps keep page 2 to its length: the model adds up to 1 performance (latest quarter),
  // 1 credit (watch / offsets), 2 growth and 1 industry item next to the code-written lines.
  const section = (kind: string) => (kind === "risk" ? "credit" : kind === "context" ? "performance" : kind);
  const cap: Record<string, number> = { performance: bridgeItem ? 1 : 2, credit: serviceItem ? 1 : 2, growth: 2, industry: 1 };
  const used: Record<string, number> = {};
  const modelItems = parsed.insights.map((i) => item(i.kind, i.text, i.evidenceIds)).filter((i) => i.text && i.evidenceIds.length > 0)
    .filter((i) => { const k = section(i.kind); used[k] = (used[k] ?? 0) + 1; return used[k] <= (cap[k] ?? 0); });
  const insights = [
    ...(lendingItem ? [lendingItem] : []),
    ...(ratingItem ? [ratingItem] : []),
    ...(bridgeItem ? [bridgeItem] : []),
    ...(marginItem ? [marginItem] : []),
    ...modelItems.filter((i) => section(i.kind) === "performance"),
    ...(cashItem ? [cashItem] : []),
    ...(wcItem ? [wcItem] : []),
    ...modelItems.filter((i) => section(i.kind) === "credit"),
    ...(serviceItem ? [serviceItem] : []),
    ...modelItems.filter((i) => !["performance", "credit"].includes(section(i.kind))),
  ].filter((i) => i.evidenceIds.length > 0);
  if (!insights.length) throw new Error("Gemini returned no insight with a traceable public source.");
  return insights;
}
