import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
// Local integration: Daksh's metrics engine (via the pipeline bundle) replaces buildFinancials() here.
// Vidit's calculator stays in src/lib/financials.ts for his tests and the fixed pilot previews.
import { bundleToMemoParts, getEngineBundle } from "@/lib/engine-bundle";
import { listMemos, saveMemo } from "@/lib/db";
import { generateInsights } from "@/lib/insights";
import { normalizePublicSources } from "@/lib/research";
import type { Memo } from "@/lib/types";
import { guardLocalMutation } from "@/lib/local-request";

export const runtime = "nodejs";

const SourceInput = z.object({
  title: z.string().min(1).max(160),
  url: z.url(),
  publishedAt: z.iso.date(),
  note: z.string().min(1).max(800),
  kind: z.enum(["public-news", "company-release", "earnings-transcript"]),
});
const RequestSchema = z.object({
  ticker: z.string().trim().min(1).max(8).regex(/^[A-Za-z.-]+$/),
  publicSources: z.array(SourceInput).max(8).default([]),
  /** Re-run the data pipeline even when a bundle already exists. */
  refresh: z.boolean().default(false),
});

export async function GET() {
  return NextResponse.json({ memos: listMemos() });
}

export async function POST(request: NextRequest) {
  const blocked = guardLocalMutation(request, "json");
  if (blocked) return blocked;
  try {
    const input = RequestSchema.parse(await request.json());
    const bundle = await getEngineBundle(input.ticker, { refresh: input.refresh });
    const financials = bundleToMemoParts(bundle);
    const publicSources = normalizePublicSources(input.publicSources);
    // Analyst-entered sources first, so Vidit's "Dated public evidence" block keeps showing them ahead of Dom's headlines.
    const sources = [...publicSources, ...financials.sources];
    const factSource = new Map(financials.facts.map((fact) => [fact.id, fact.sourceId]));
    const generated = await generateInsights(financials.metrics, sources, financials.annualTrends, factSource, financials.engine?.table);
    const memo: Memo = {
      id: crypto.randomUUID(),
      company: financials.company,
      generatedAt: new Date().toISOString(),
      periodLabel: financials.periodLabel,
      facts: financials.facts,
      metrics: financials.metrics,
      annualTrends: financials.annualTrends,
      quarterlyTrends: financials.quarterlyTrends,
      insights: generated.insights,
      sources,
      ...(financials.debtMaturities ? { debtMaturities: financials.debtMaturities } : {}),
      engine: financials.engine,
      warnings: [...financials.warnings, ...(generated.warning ? [generated.warning] : [])],
      generationMode: generated.mode,
      reviewStatus: "draft",
    };
    saveMemo(memo);
    return NextResponse.json({ memo }, { status: 201 });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Memo generation failed.";
    return NextResponse.json({ error: message }, { status: error instanceof z.ZodError ? 400 : 503 });
  }
}
