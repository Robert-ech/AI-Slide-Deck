// Gemini narrative path (local integration). Uses a stand-in client; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { draftInsightsWithGemini } from "../src/lib/insights-gemini";
import type { Metric, Source } from "../src/lib/types";

const sources: Source[] = [
  { id: "sec:0000000000-26-000001", title: "10-K", url: "https://www.sec.gov/x", kind: "filing", access: "public" },
  { id: "ctx:YETI:results-1", title: "10-K MD&A excerpt", url: "https://www.sec.gov/x", kind: "filing", access: "public", note: "Explains: Revenue. SYNTHETIC" },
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
