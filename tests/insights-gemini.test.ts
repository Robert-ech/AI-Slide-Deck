// Gemini narrative path (local integration). Uses a stand-in client; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { draftInsightsWithGemini } from "../src/lib/insights-gemini";
import type { Metric, Source } from "../src/lib/types";

const sources: Source[] = [
  { id: "sec:0000000000-26-000001", title: "10-K", url: "https://www.sec.gov/x", kind: "filing", access: "public" },
  { id: "ctx:YETI:results-1", title: "10-K MD&A excerpt", url: "https://www.sec.gov/x", kind: "filing", access: "public", note: "Explains: Revenue. SYNTHETIC: Services up $37.8 billion, Cloud up $15.5 billion; $10.0 billion committed lines." },
  { id: "lic:1", title: "Licensed", url: "https://example.com", kind: "industry", access: "licensed" },
];
const metrics: Metric[] = [{ id: "revenue", label: "Revenue", period: "FY2025", value: 100, unit: "USD", formula: "reported",
  inputFactIds: ["f1"], status: "reported" }];
const input = { metrics, sources, annual: [], factSource: new Map([["f1", "sec:0000000000-26-000001"]]) };
const client = (content: string, seen?: (body: Record<string, unknown>) => void) => ({ chat: { completions: {
  create: async (body: Record<string, unknown>) => { seen?.(body); return { choices: [{ message: { content } }] }; } } } });

test("keeps cited insights, strips brackets, drops uncited and licensed citations; licensed sources are never sent", async () => {
  let sent = "";
  const out = await draftInsightsWithGemini(input, client(JSON.stringify({ insights: [
    { kind: "performance", text: "Revenue grew on wholesale.", evidenceIds: ["[ctx:YETI:results-1]"] },
    { kind: "risk", text: "Uncited claim.", evidenceIds: ["made-up"] },
    { kind: "context", text: "Licensed claim.", evidenceIds: ["lic:1"] },
  ] }), (b) => { sent = JSON.stringify(b); }));
  assert.equal(out.length, 1);
  assert.deepEqual(out[0].evidenceIds, ["ctx:YETI:results-1"]);
  assert.ok(!sent.includes("lic:1"));
  assert.ok(sent.includes("ctx:YETI:results-1"));
});

test("code-fenced JSON is accepted; nothing traceable throws so the caller falls back", async () => {
  const fenced = "```json\n" + JSON.stringify({ insights: [{ kind: "credit", text: "x", evidenceIds: ["sec:0000000000-26-000001"] }] }) + "\n```";
  assert.equal((await draftInsightsWithGemini(input, client(fenced))).length, 1);
  await assert.rejects(draftInsightsWithGemini(input, client(JSON.stringify({ insights: [{ kind: "credit", text: "x", evidenceIds: [] }] }))), /no insight/);
  await assert.rejects(draftInsightsWithGemini(input, client("not json")));
});

test("one item per memo section is kept up to each section's cap; industry items are allowed", async () => {
  const id = ["ctx:YETI:results-1"];
  const items = [
    ...["p1", "p2", "p3"].map((text) => ({ kind: "performance", text, evidenceIds: id })),
    { kind: "credit", text: "c1", evidenceIds: id }, { kind: "risk", text: "c2", evidenceIds: id }, { kind: "risk", text: "c3", evidenceIds: id },
    { kind: "growth", text: "g1", evidenceIds: id },
    { kind: "industry", text: "i1", evidenceIds: id }, { kind: "industry", text: "i2", evidenceIds: id },
  ];
  const out = await draftInsightsWithGemini(input, client(JSON.stringify({ insights: items })));
  assert.deepEqual(out.map((i) => i.text), ["p1", "p2", "c1", "c2", "g1", "i1"]);
});

test("revenue bridge and debt service figures come from code, not the model", async () => {
  const sec = "sec:0000000000-26-000001";
  const withData = {
    ...input,
    annual: [
      { period: "FY2024", end: "2024-12-31", revenue: 350e9, ebitda: null, revenueYoY: null, ebitdaYoY: null, revenueFactIds: [], ebitdaFactIds: [] },
      { period: "FY2025", end: "2025-12-31", revenue: 402.8e9, ebitda: null, revenueYoY: null, ebitdaYoY: null, revenueFactIds: [], ebitdaFactIds: [] },
    ],
    metrics: [...metrics, { id: "engine.interest_expense", label: "Interest expense", period: "FY2025", value: 736e6, unit: "USD" as const,
      formula: "reported", inputFactIds: ["f1"], status: "reported" as const }],
  };
  const out = await draftInsightsWithGemini(withData, client(JSON.stringify({
    revenueDrivers: { text: "Services +$37.8B and Cloud +$15.5B.", evidenceIds: ["ctx:YETI:results-1"] },
    debtTerms: { text: "senior unsecured notes; $10.0B committed lines, all undrawn", evidenceIds: ["ctx:YETI:results-1"] },
    insights: [{ kind: "credit", text: "Watch: x. Offsets: y.", evidenceIds: [sec] }],
  })));
  assert.equal(out[0].text, "FY2024 $350.0B → FY2025 $402.8B (+$52.8B, 15.1%): Services +$37.8B and Cloud +$15.5B.");
  assert.deepEqual(out[0].evidenceIds, ["ctx:YETI:results-1", sec]);
  assert.equal(out[2].text, "Debt service: $736.0M interest in FY2025; senior unsecured notes; $10.0B committed lines, all undrawn.");
});

test("margin and EBITDA / FCF lines are computed from the engine table; untraceable numbers are rejected", async () => {
  const { marginMoves, cashMoves, numbersTraceable } = await import("../src/lib/insights-gemini");
  const cell = (period: string, value: number) => ({ period, value, unit: "percent" as const, status: "ok" as const, reason: null, flags: [], formula: "", sourceIds: ["sec:1"] });
  const row = (key: string, a: number, b: number) => ({ key, label: key, group: "", cells: [cell("FY2025", a), cell("FY2026", b)] });
  const table = [row("gross_margin", 24.13, 24.21), row("operating_margin", 4.35, 4.22), row("ebitda_margin", 6.27, 6.23),
    row("ebitda", 42.321e9, 44.028e9), row("fcf", 12.66e9, 14.923e9), row("distributions", 11.182e9, 15.595e9)];
  assert.equal(marginMoves(table)?.text, "Margins FY2026: gross 24.2% (+8bp), operating 4.2% (−13bp), EBITDA 6.2% (−4bp)");
  assert.equal(cashMoves(table)?.text, "EBITDA / FCF FY2026: EBITDA $44.0B (+$1.7B); FCF $14.9B (+$2.3B); distributions $15.6B, 105% of FCF");
  const { workingCapitalMoves } = await import("../src/lib/insights-gemini");
  const wc = [row("dio", 40.25, 40.12), row("dso", 5.40, 5.77), row("dpo", 41.84, 42.99), row("ccc", 3.81, 2.90)];
  assert.equal(workingCapitalMoves(wc)?.text, "Working capital FY2026: inventory 40.1 days (−0.1), receivables 5.8 (+0.4), payables 43.0 (+1.1); cash conversion cycle 2.9 days (−0.9)");
  assert.ok(numbersTraceable("rests on 4.7% growth and 1.0x leverage", "4.7% revenue growth; 1.0x gross leverage"));
  assert.ok(!numbersTraceable("rests on 9.9% growth", "4.7% revenue growth"));
});

test("credit rating grades must appear in the cited ratings excerpt", async () => {
  const { gradesTraceable } = await import("../src/lib/insights-gemini");
  const table = "Rating agency Commercial paper Long-term debt Standard & Poor's A-1+ AA Moody's Investors Service P-1 Aa2 Fitch Ratings F1+ AA";
  assert.ok(gradesTraceable("S&P AA · Moody's Aa2 · Fitch AA (long-term debt, as of October 31, 2026)", table));
  assert.ok(!gradesTraceable("S&P AA+ · Moody's Aa1", table));
  assert.ok(!gradesTraceable("No ratings stated", table));
});
