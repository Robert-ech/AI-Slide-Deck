// Local integration (docs/INTEGRATION.md): narrative drafting with Gemini through its OpenAI-compatible API,
// used only when OPENAI_API_KEY is not set and LLM_API_KEY is (the same settings Dom's reputation.py uses).
// Follows Vidit's rules in insights.ts: public evidence only, every insight cites a supplied source id,
// no causal claim unless a source states it, estimates are not covenant measures.
import OpenAI from "openai";
import { z } from "zod";
import type { Insight, Metric, Source, TrendPoint } from "./types";

const InsightSchema = z.object({
  insights: z.array(z.object({
    kind: z.enum(["performance", "credit", "growth", "risk", "context"]),
    text: z.string(),
    evidenceIds: z.array(z.string()),
  })),
});

const SYSTEM = [
  "You draft exactly 3 concise banker-style credit research insights for a credit memo, using ONLY the supplied PUBLIC evidence: one 'performance', one 'credit' or 'risk', and one 'growth'.",
  "Each insight is at most 40 words. Write money as $1.87B or $73.8M and percentages with at most one decimal (2.1%, 16%); never write full digit strings like $1,868,494,000.",
  "Cite at most 2 source ids per insight, choosing the most specific ones.",
  "Sources of kind 'filing' with a note are verbatim 10-K/10-Q excerpts; their note says which metrics they explain. Use them to explain WHY revenue, margins, cash flow, leverage or liquidity changed.",
  "Sources of kind 'public-news' are recent headlines; use them only for context or risk, never as proof of a financial figure.",
  "Never infer a causal driver unless a source states it. Do not make an underwriting decision. If data is missing, say so.",
  "Estimated EBITDA, leverage and fixed charge coverage are screening ratios, not covenant measures.",
  "Every insight must cite at least one source id from the supplied list, copied exactly (e.g. \"ctx:YETI:debt_note-1\" or \"sec:0001670592-26-000010\").",
  "Reply with JSON only: {\"insights\": [{\"kind\": \"performance\"|\"credit\"|\"growth\"|\"risk\"|\"context\", \"text\": string, \"evidenceIds\": [string]}]}.",
].join(" ");

type ChatClient = { chat: { completions: { create: (body: Record<string, unknown>) => Promise<{ choices: { message: { content: string | null } }[] }> } } };

export type GeminiDraftInput = {
  metrics: Metric[];
  sources: Source[];
  annual: TrendPoint[];
  factSource: Map<string, string>;
};

function evidenceFor(metric: Metric, factSource: Map<string, string>): string[] {
  return [...new Set(metric.inputFactIds.map((id) => factSource.get(id)).filter((id): id is string => Boolean(id)))];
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
        metrics, annualTrends: input.annual,
        sources: publicSources.map(({ id, title, kind, url, publishedAt, note }) => ({ id, title, kind, url, publishedAt, note })),
      }) },
    ],
  });
  const raw = response.choices[0]?.message?.content ?? "";
  const json = raw.trim().replace(/^```(?:json)?\s*/i, "").replace(/```$/, "");
  const parsed = InsightSchema.parse(JSON.parse(json));
  // Keep only insights whose citations resolve to supplied public sources (uncited claims are dropped).
  // Three insights fit Vidit's page 2 with the source register; more push it past one letter page.
  const insights: Insight[] = parsed.insights.slice(0, 3).map((item) => ({
    id: crypto.randomUUID(), kind: item.kind, text: item.text.trim(),
    evidenceIds: [...new Set(item.evidenceIds.map((id) => id.replace(/^\[|\]$/g, "").trim()))].filter((id) => allowedIds.has(id)).slice(0, 2),
    reviewed: false,
  })).filter((item) => item.text && item.evidenceIds.length > 0);
  if (!insights.length) throw new Error("Gemini returned no insight with a traceable public source.");
  return insights;
}
