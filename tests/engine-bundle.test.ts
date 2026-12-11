// Adapter tests: Daksh's engine bundle -> Vidit's Memo shape (local integration, docs/INTEGRATION.md).
// metrics.json fixtures are real engine output for six companies (SEC pulls dated Nov 2026).
// The context.py / reputation.py objects below are SYNTHETIC test inputs that only exercise the mapping.
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { accessionFromUrl, bundleToMemoParts, getEngineBundle, loadBundle } from "../src/lib/engine-bundle";
import type { ContextFile, EngineMetricsFile, ReputationFile } from "../src/lib/engine-types";

const FIXTURES = path.join(__dirname, "fixtures", "engine-bundles");
const TICKERS = ["AAPL", "BBWI", "COST", "NKE", "TSLA", "YETI"];

function bundleDir(): string {
  const dir = mkdtempSync(path.join(tmpdir(), "bundles-"));
  cpSync(FIXTURES, dir, { recursive: true });
  return dir;
}

test("accession is read from SEC archive URLs", () => {
  assert.equal(accessionFromUrl("https://www.sec.gov/Archives/edgar/data/701985/000070198526000008/bbwi-20260131.htm"), "0000701985-26-000008");
  assert.equal(accessionFromUrl("https://example.com/x"), null);
});

test("missing bundle returns null; wrong ticker or bad file is rejected", () => {
  const dir = bundleDir();
  try {
    assert.equal(loadBundle("MSFT", dir), null);
    assert.throws(() => loadBundle("../etc", dir), /Invalid ticker/);
    writeFileSync(path.join(dir, "AAPL", "metrics.json"), JSON.stringify({ hello: 1 }));
    assert.throws(() => loadBundle("AAPL", dir), /not engine output/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("no autorun: a missing bundle gives the pipeline command", async () => {
  const dir = bundleDir();
  const saved = { auto: process.env.ENGINE_AUTORUN, dir: process.env.ENGINE_BUNDLES_DIR };
  process.env.ENGINE_AUTORUN = "0"; process.env.ENGINE_BUNDLES_DIR = dir;
  try {
    await assert.rejects(getEngineBundle("MSFT"), /python3 pipeline\/run.py MSFT/);
    const ok = await getEngineBundle("bbwi");
    assert.equal(ok.ticker, "BBWI");
  } finally {
    if (saved.auto === undefined) delete process.env.ENGINE_AUTORUN; else process.env.ENGINE_AUTORUN = saved.auto;
    if (saved.dir === undefined) delete process.env.ENGINE_BUNDLES_DIR; else process.env.ENGINE_BUNDLES_DIR = saved.dir;
    rmSync(dir, { recursive: true, force: true });
  }
});

for (const ticker of TICKERS) {
  test(`${ticker}: every page-1 number comes from the engine's headline 10-K year, with a resolvable source`, () => {
    const dir = bundleDir();
    try {
      const bundle = loadBundle(ticker, dir)!;
      const m: EngineMetricsFile = bundle.metrics;
      const parts = bundleToMemoParts(bundle);
      const h = m.periods.headline;
      const byId = new Map(parts.metrics.map((x) => [x.id, x]));
      const sourceIds = new Set(parts.sources.map((s) => s.id));
      const factById = new Map(parts.facts.map((f) => [f.id, f]));

      for (const [app, engine] of [["revenue", "revenue"], ["cash", "cash"], ["debt", "total_funded_debt"], ["ebitda", "ebitda"]] as const) {
        const metric = byId.get(app);
        assert.ok(metric, `${app} present`);
        assert.equal(metric.period, h);
        assert.equal(metric.value, m.metrics[engine][h].value, `${app} equals engine ${engine} ${h}`);
        if (metric.value !== null) {
          assert.ok(metric.inputFactIds.length > 0, `${app} has facts`);
          for (const id of metric.inputFactIds) assert.ok(sourceIds.has(factById.get(id)!.sourceId), `${app} source resolves`);
        }
      }
      // Cash and debt are 10-K figures, never a later 10-Q (Ashley: FY-end balances from the 10-K)
      for (const id of byId.get("cash")!.inputFactIds) assert.equal(factById.get(id)!.form.startsWith("10-K"), true, "cash from 10-K");
      // Percent units: fraction x100
      const gm = byId.get("gross-margin")!;
      if (gm.value !== null) assert.ok(gm.value > 1 && gm.value < 100, `gross margin in points: ${gm.value}`);
      assert.equal(byId.get("leverage")!.value, m.metrics.gross_leverage[h].value);
      // Estimated stays estimated (amber)
      for (const metric of parts.metrics) {
        const name = metric.id.startsWith("engine.") ? metric.id.slice(7) : null;
        if (name && m.metrics[name]?.[metric.period]?.status === "estimated") assert.equal(metric.status, "estimated");
      }
      // Trends: the three 10-K columns, oldest first
      assert.deepEqual(parts.annualTrends.map((p) => p.period), [...m.periods.columns].sort());
      // Facts all point at known sources
      for (const f of parts.facts) assert.ok(sourceIds.has(f.sourceId), `fact ${f.id} source`);
      // Failed engine checks become warnings and stay on the memo
      const failed = m.checks.filter((c) => !c.passed);
      assert.equal(parts.warnings.filter((w) => w.startsWith("Engine check failed")).length, failed.length);
      assert.equal(parts.engine.checks.length, m.checks.length);
      // Page 3 table: one cell per column per row
      for (const row of parts.engine.table) assert.equal(row.cells.length, m.periods.columns.length);
      // No context/reputation files in the fixture: sections are reported missing, not invented
      assert.equal(parts.engine.reputation, null);
      assert.equal(parts.engine.excerptCount, 0);
      assert.ok(parts.warnings.some((w) => w.startsWith("Filing excerpts (context.py) unavailable")));
    } finally { rmSync(dir, { recursive: true, force: true }); }
  });
}

test("answer key (tests/answer_key.json in the engine): adapter passes the figures through unchanged", () => {
  const dir = bundleDir();
  try {
    const expect: Record<string, Record<string, number>> = {
      AAPL: { revenue: 478834000000, debt: 80111000000, cash: 36305000000 },
      BBWI: { revenue: 7291000000, debt: 3892000000, cash: 953000000 },
      YETI: { revenue: 1868494000, debt: 73828000, cash: 188342000 },
    };
    for (const [ticker, values] of Object.entries(expect)) {
      const byId = new Map(bundleToMemoParts(loadBundle(ticker, dir)!).metrics.map((x) => [x.id, x]));
      for (const [id, value] of Object.entries(values)) assert.equal(byId.get(id)!.value, value, `${ticker} ${id}`);
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("BBWI debt split and maturities reach the memo", () => {
  const dir = bundleDir();
  try {
    const parts = bundleToMemoParts(loadBundle("BBWI", dir)!);
    const fy = parts.engine.debtComposition.find((y) => y.label === "FY2025")!;
    assert.equal(fy.status, "ok");
    assert.equal(fy.segments.find((s) => s.seniority === "senior")!.value, 3408000000);
    assert.ok(fy.sourceIds.length > 0);
    assert.ok(parts.debtMaturities);
    assert.equal(parts.debtMaturities!.buckets[0].unclassified, 284);
    assert.equal(parts.debtMaturities!.reviewed, true);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("context.py excerpts and reputation.py output are mapped (synthetic inputs)", () => {
  const dir = bundleDir();
  try {
    const context: ContextFile = {
      company: { name: "Bath & Body Works", ticker: "BBWI", cik: "0000701985" },
      filing_text: [{ id: "debt_note-1", topic: "debt_note", supports: ["ltd_total", "fixed_charge_coverage_ratio", "beta"], form: "10-K",
        period_end: "2026-01-31", section: "Note 10", filing: "https://www.sec.gov/Archives/edgar/data/701985/000070198526000008/bbwi-20260131.htm",
        text: "SYNTHETIC TEST TEXT about notes outstanding." }],
    };
    const reputation: ReputationFile = {
      reputation_flag: { unit: "label", period: "90d", value: null, link: "https://www.sec.gov/Archives/edgar/data/701985/000070198526000008/bbwi-20260131.htm" },
      headlines: [{ date: "2026-11-20", tag: "-", title: "SYNTHETIC headline", url: "https://news.example.com/a" }],
      reputation_summary: { text: "Not summarized: no LLM_API_KEY set.", legal_excerpt: null, as_of: "2026-12-01" },
    };
    writeFileSync(path.join(dir, "BBWI", "context.json"), JSON.stringify(context));
    writeFileSync(path.join(dir, "BBWI", "reputation.json"), JSON.stringify(reputation));
    const parts = bundleToMemoParts(loadBundle("BBWI", dir)!);
    const excerpt = parts.sources.find((s) => s.id === "ctx:BBWI:debt_note-1")!;
    assert.equal(excerpt.title, "BBWI 10-K Note 10 excerpt: debt note (2026-01-31)");
    assert.match(excerpt.note!, /Explains: Total funded debt, Fixed charge coverage\./);
    assert.equal(excerpt.publishedAt, undefined, "excerpts stay out of Vidit's dated-evidence block");
    assert.equal(parts.engine.excerptCount, 1);
    const news = parts.sources.find((s) => s.kind === "public-news")!;
    assert.equal(news.publishedAt, "2026-11-20");
    assert.equal(parts.engine.reputation!.summarized, false);
    assert.ok(parts.warnings.some((w) => w.startsWith("Reputation flag not set")));
    assert.ok(parts.engine.reputation!.legalSourceId);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("check details show dollars, not raw integers", async () => {
  const { humanizeDetail } = await import("../src/lib/engine-format");
  assert.equal(humanizeDetail("maturities 8177000000 vs total funded debt 6584000000.0"), "maturities $8.18B vs total funded debt $6.58B");
  assert.equal(humanizeDetail("quarters 73828000 vs annual 0"), "quarters $73.8M vs annual 0");
});

test("malformed or partial bundle files never crash the memo (review findings)", () => {
  const dir = bundleDir();
  try {
    const metricsPath = path.join(dir, "BBWI", "metrics.json");
    const m = JSON.parse(readFileSync(metricsPath, "utf8"));
    delete m.series; delete m.checks;
    m.metrics.revenue.FY2025.sources = undefined; m.metrics.revenue.FY2025.flags = undefined; m.metrics.revenue.FY2025.formula = null;
    writeFileSync(metricsPath, JSON.stringify(m));
    writeFileSync(path.join(dir, "BBWI", "context.json"), JSON.stringify({ company: {}, filing_text: [{ id: "x", text: "SYNTHETIC", supports: null }, null, { id: "y" }] }));
    writeFileSync(path.join(dir, "BBWI", "reputation.json"), JSON.stringify({ reputation_flag: null, headlines: [null, { title: "SYNTHETIC", url: "https://news.example.com" }], reputation_summary: null }));
    writeFileSync(path.join(dir, "BBWI", "cross_check.json"), JSON.stringify({ tolerance: 0.02 }));
    writeFileSync(path.join(dir, "BBWI", "manifest.json"), JSON.stringify({ ticker: "BBWI", steps: { context: null, pull: { ok: true } } }));
    const parts = bundleToMemoParts(loadBundle("BBWI", dir)!);
    assert.equal(parts.metrics.find((x) => x.id === "revenue")!.value, 7291000000);
    assert.equal(parts.engine.excerptCount, 1);
    assert.equal(parts.engine.reputation!.headlines.length, 1);
    assert.equal(parts.engine.debtComposition.length, 0);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("cross-check warns only on real differences; not-meaningful stays unavailable", () => {
  const dir = bundleDir();
  try {
    writeFileSync(path.join(dir, "BBWI", "cross_check.json"), JSON.stringify({ tolerance: 0.02, rows: [
      { metric: "revenue", period_end: "2026-01-31", engine: 1, source_check: 1, diff_pct: 0, flag: "ok" },
      { metric: "cash", period_end: "2026-01-31", engine: 100, source_check: 90, diff_pct: 0.1, flag: "diff" },
    ] }));
    const metricsPath = path.join(dir, "BBWI", "metrics.json");
    const m = JSON.parse(readFileSync(metricsPath, "utf8"));
    m.metrics.gross_leverage.FY2025 = { ...m.metrics.gross_leverage.FY2025, value: null, status: "not_meaningful", reason: "ebitda <= 0" };
    writeFileSync(metricsPath, JSON.stringify(m));
    const parts = bundleToMemoParts(loadBundle("BBWI", dir)!);
    const cc = parts.warnings.filter((w) => w.startsWith("Cross-check"));
    assert.equal(cc.length, 1);
    assert.match(cc[0], /cash .* 10\.0%/);
    const lev = parts.metrics.find((x) => x.id === "leverage")!;
    assert.equal(lev.status, "unavailable");
    assert.equal(lev.unavailableReason, "ebitda <= 0");
    // leverage now sits under the debt bars, not in the table: a not-meaningful multiple is left out, never shown as a number
    assert.ok(!parts.engine.table.some((r) => r.key === "gross_leverage" || r.key === "interest_coverage"));
    const fy25 = parts.engine.debtComposition.find((y) => y.label === "FY2025");
    if (fy25) assert.equal(fy25.leverage?.gross, null);
    assert.ok(parts.annualTrends.every((p) => p.grossProfit !== null), "gross profit comes through from inputs.gross");
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("logo.png from the pipeline is embedded as a data URI; no logo gives null", () => {
  const dir = bundleDir();
  try {
    assert.equal(bundleToMemoParts(loadBundle("YETI", dir)!).engine.logo, null);
    const png = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(32)]);
    writeFileSync(path.join(dir, "YETI", "logo.png"), png);
    const logo = bundleToMemoParts(loadBundle("YETI", dir)!).engine.logo!;
    assert.ok(logo.startsWith("data:image/png;base64,"));
    assert.deepEqual(Buffer.from(logo.split(",")[1], "base64"), png);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("bundles from an older pipeline, without a manifest, or over 24 hours old are stale", async () => {
  const { bundleIsStale, PIPELINE_VERSION } = await import("../src/lib/engine-bundle");
  const dir = bundleDir();
  try {
    const b = loadBundle("YETI", dir)!;
    const now = Date.parse("2026-12-02T12:00:00Z");
    assert.equal(bundleIsStale({ ...b, manifest: null }, now), true);
    const fresh = { ticker: "YETI", created_at: "2026-12-02T10:00:00+00:00", pipeline_version: PIPELINE_VERSION, steps: {} };
    assert.equal(bundleIsStale({ ...b, manifest: fresh }, now), false);
    assert.equal(bundleIsStale({ ...b, manifest: { ...fresh, pipeline_version: undefined } }, now), true);
    assert.equal(bundleIsStale({ ...b, manifest: { ...fresh, created_at: "2026-11-30T10:00:00+00:00" } }, now), true);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("a stale bundle that cannot be rebuilt is still used, with a note", async () => {
  const dir = bundleDir();
  const saved = { dir: process.env.ENGINE_BUNDLES_DIR, py: process.env.PYTHON_BIN };
  process.env.ENGINE_BUNDLES_DIR = dir; process.env.PYTHON_BIN = "false";   // the rebuild fails at once
  try {
    const b = await getEngineBundle("YETI");          // fixture has no manifest, so it is stale
    assert.match(b.staleNote ?? "", /refreshing failed/);
    assert.match(bundleToMemoParts(b).warnings[0], /^Data from .* was used because refreshing failed/);
  } finally {
    if (saved.dir === undefined) delete process.env.ENGINE_BUNDLES_DIR; else process.env.ENGINE_BUNDLES_DIR = saved.dir;
    if (saved.py === undefined) delete process.env.PYTHON_BIN; else process.env.PYTHON_BIN = saved.py;
    rmSync(dir, { recursive: true, force: true });
  }
});
