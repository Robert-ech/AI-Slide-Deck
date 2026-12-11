// Local integration (docs/INTEGRATION.md): narrative drafting with Gemini through its OpenAI-compatible API,
// used only when OPENAI_API_KEY is not set and LLM_API_KEY is (the same settings Dom's reputation.py uses).
// Follows Vidit's rules in insights.ts: public evidence only, every insight cites a supplied source id,
// no causal claim unless a source states it, estimates are not covenant measures.
// One call fills each memo section (performance, credit, growth, industry). Figures that must be exact
// (the revenue bridge, interest paid and implied rate) are written by code; the model only adds the wording.
import OpenAI from "openai";
import { z } from "zod";
import type { Insight, Metric, Source, TrendPoint } from "./types";

const Cited = z.object({ text: z.string(), evidenceIds: z.array(z.string()) });
const InsightSchema = z.object({
  revenueDrivers: Cited.nullish(),
  debtTerms: Cited.nullish(),
  insights: z.array(z.object({
    kind: z.enum(["performance", "credit", "growth", "risk", "context", "industry"]),
    text: z.string(),
    evidenceIds: z.array(z.string()),
  })),
});

const SYSTEM = [
  "You write the narrative sections of a banker-style credit memo, using ONLY the supplied PUBLIC evidence.",
  "Fill these fields:",
  "'revenueDrivers': at most 25 words naming the largest drivers of the latest fiscal-year revenue change shown in revenueBridge, from the results_of_operations excerpts: segments, regions or business lines first, then the underlying reasons (e.g. 'Google Services +$37.8B and Google Cloud +$15.5B, on search, YouTube ads and AI infrastructure demand' or 'higher U.S. and international comparable sales from more transactions and larger tickets'). Begin with the drivers themselves; do NOT write 'revenue increased', the total, or the total change (the memo prints those). Give a driver a $ or % amount only when the filing states that amount for the change, and never list a sub-total that overlaps others (a product-family total inside a segment, total company growth) as if it were an additive driver. Null if no excerpt explains the change.",
  "'debtTerms': only when a debt_note excerpt is supplied: at most 25 words, in your own words as short lower-case clauses separated by semicolons, covering what the note states about seniority (senior / subordinated, unsecured / secured), the borrower or guarantors, committed credit lines and how much is undrawn, and financial covenants (e.g. 'senior unsecured notes; $15.0B committed lines, all undrawn; no financial covenants restricting dividends'). Never quote the filing's sentences. Leave out any item the note does not state; never write 'not mentioned' or 'not disclosed'. No interest amounts or rates (the memo prints those). Cite the debt_note excerpt. Null otherwise.",
  "'insights': short items tagged with the memo section they belong to:",
  "'performance' (0-1 item): if a 10-Q results excerpt is supplied, one sentence on the latest quarter's revenue and why it moved.",
  "'credit' (exactly 1 item): 'Watch: <main risks>. Offsets: <what mitigates them>.' from the key_risks, liquidity_and_capital and market_risk excerpts and the leverage and cash metrics.",
  "'growth' (exactly 2 items when a strategy_and_outlook or recent_developments excerpt is supplied, otherwise 0-1): two different growth initiatives, investments, deals or events from those excerpts, each tied to the figures it affects; prefer dated events from recent_developments for one of them. Not cash-flow commentary, dividends or share buybacks. State the effect only when the source states it; no vague endings like 'impacting segment allocations' or 'affecting capital expenditures'.",
  "'industry' (exactly 1 item): the market the company sells into, its main segments or geographies, and its competitive position, from the competition, segments_and_geography and business_overview excerpts.",
  "Each text is at most 40 words. Write money as $1.87B or $73.8M and percentages with at most one decimal (2.1%, 16%); never write full digit strings like $1,868,494,000. Use only figures that appear in the supplied metrics or sources.",
  "Cite at most 2 source ids per text, choosing the most specific ones. Sources of kind 'filing' with a note are verbatim 10-K/10-Q excerpts; the excerpt topic is in the title and the note says which metrics it explains.",
  "Sources of kind 'public-news' are recent headlines; use them only for context or risk, never as proof of a financial figure.",
  "Do not mention interest coverage (EBITDA / interest); the memo reports leverage instead.",
  "Never infer a causal driver or a dollar amount unless a source states it. Do not make an underwriting decision or a pass/fail judgment. Skip an item rather than guess.",
  "Every text must cite at least one source id from the supplied list, copied exactly as given.",
  "Reply with JSON only: {\"revenueDrivers\": {\"text\": string, \"evidenceIds\": [string]} | null, \"debtTerms\": {\"text\": string, \"evidenceIds\": [string]} | null, \"insights\": [{\"kind\": \"performance\"|\"credit\"|\"growth\"|\"industry\", \"text\": string, \"evidenceIds\": [string]}]}.",
].join(" ");

type ChatClient = { chat: { completions: { create: (body: Record<string, unknown>) => Promise<{ choices: { message: { content: string | null } }[] }> } } };

export type GeminiDraftInput = {
  metrics: Metric[];
  sources: Source[];
  annual: TrendPoint[];
  factSource: Map<string, string>;
};

function evidenceFor(metric: Metric | undefined, factSource: Map<string, string>): string[] {
  if (!metric) return [];
  return [...new Set(metric.inputFactIds.map((id) => factSource.get(id)).filter((id): id is string => Boolean(id)))];
}

const fmt = (v: number) => (Math.abs(v) >= 1e9 ? `$${(v / 1e9).toFixed(1)}B` : `$${(v / 1e6).toFixed(1)}M`);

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
        metrics, annualTrends: input.annual, revenueBridge: bridge,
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

  // Code-written lines: revenue bridge (with the model's drivers) and debt service (with the note's terms).
  const drivers = parsed.revenueDrivers && cite(parsed.revenueDrivers.evidenceIds).length ? parsed.revenueDrivers : null;
  const terms = parsed.debtTerms && cite(parsed.debtTerms.evidenceIds).length ? parsed.debtTerms : null;
  const revenueIds = evidenceFor(input.metrics.find((m) => m.id === "revenue"), input.factSource);
  const interestIds = evidenceFor(input.metrics.find((m) => m.id === "engine.interest_expense"), input.factSource);
  const bridgeItem = bridge && drivers ? item("performance", `${bridge}: ${driversOnly(drivers.text)}.`, [...drivers.evidenceIds, ...revenueIds]) : null;
  const serviceItem = service ? item("credit", terms ? `${service}; ${lowerFirst(clause(terms.text))}.` : `${service}.`, [...(terms?.evidenceIds ?? []), ...interestIds]) : null;

  // Section caps keep page 2 to its length: performance 2, credit/risk 2, growth 2, industry 1.
  const section = (kind: string) => (kind === "risk" ? "credit" : kind === "context" ? "performance" : kind);
  const cap: Record<string, number> = { performance: bridgeItem ? 1 : 2, credit: serviceItem ? 1 : 2, growth: 2, industry: 1 };
  const used: Record<string, number> = {};
  const modelItems = parsed.insights.map((i) => item(i.kind, i.text, i.evidenceIds)).filter((i) => i.text && i.evidenceIds.length > 0)
    .filter((i) => { const k = section(i.kind); used[k] = (used[k] ?? 0) + 1; return used[k] <= (cap[k] ?? 0); });
  const insights = [
    ...(bridgeItem ? [bridgeItem] : []),
    ...modelItems.filter((i) => section(i.kind) === "performance"),
    ...modelItems.filter((i) => section(i.kind) === "credit"),
    ...(serviceItem ? [serviceItem] : []),
    ...modelItems.filter((i) => !["performance", "credit"].includes(section(i.kind))),
  ].filter((i) => i.evidenceIds.length > 0);
  if (!insights.length) throw new Error("Gemini returned no insight with a traceable public source.");
  return insights;
}
