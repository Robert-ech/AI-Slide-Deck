"use client";
// Page 3 "Credit detail" and the page-1 check alert, drawn from Daksh's metrics engine (Memo.engine).
// Local integration; see docs/INTEGRATION.md. Amber means estimated, as agreed with Ashley.

import { humanizeDetail } from "@/lib/engine-format";
import type { CreditCell, EngineMemoExtras } from "@/lib/engine-types";
import type { Memo, Source } from "@/lib/types";

function money(value: number): string {
  const sign = value < 0 ? "−" : "";
  const v = Math.abs(value);
  if (v >= 1e12) return `${sign}$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `${sign}$${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `${sign}$${(v / 1e6).toFixed(1)}M`;
  return `${sign}$${Math.round(v).toLocaleString()}`;
}

/** How a year's split was made to add up, and any model-check disagreement: shown on hover, not printed. */
function debtNotes(year: EngineMemoExtras["debtComposition"][number]): string {
  return [
    year.adjusted?.length ? `How it adds up: ${year.adjusted.join("; ")}.` : "",
    year.review?.flagged.length && !year.review.agrees
      ? `Model check flagged ${year.review.flagged.map((f) => f.line.split("|").pop()!.replace(/Member$/, "")).join(", ")}: ${year.review.note}.` : "",
  ].filter(Boolean).join("\n");
}

/** Width base for a split bar: drawn blocks only (a negative "Less: discounts..." line is listed, not drawn). */
function positiveSum(segments: { value: number | null }[]): number {
  return Math.max(1, segments.reduce((sum, s) => sum + Math.max(0, s.value ?? 0), 0));
}

export function formatCell(cell: Pick<CreditCell, "value" | "unit"> & { status?: CreditCell["status"] }, key = ""): string {
  if (cell.status === "not_meaningful") return "n.m.";
  if (cell.status === "not_applicable") return "n/a";
  if (cell.value === null || !Number.isFinite(cell.value)) return "N/A";
  if (cell.unit === "USD") return money(cell.value);
  if (cell.unit === "percent") return key.endsWith("_bp") ? `${cell.value >= 0 ? "+" : ""}${cell.value.toFixed(1)} pp` : `${cell.value.toFixed(1)}%`;
  if (cell.unit === "days") return `${cell.value.toFixed(0)} d`;
  return `${cell.value.toFixed(2)}×`;
}

function Cite({ ids, sources }: { ids: string[]; sources: Source[] }) {
  const matches = [...new Set(ids)].map((id) => sources.find((s) => s.id === id)).filter((s): s is Source => Boolean(s));
  if (!matches.length) return null;
  return <span className="dossier-citations">{matches.map((s) => <a key={s.id} href={s.url} target="_blank" rel="noreferrer" title={s.title}>[{sources.indexOf(s) + 1}]</a>)}</span>;
}

/** Source ids cited on page 3, so Vidit's source register on page 2 lists them. */
export function engineCitedSourceIds(engine: EngineMemoExtras | undefined): string[] {
  if (!engine) return [];
  return [...new Set([
    ...engine.table.flatMap((row) => row.cells.flatMap((c) => c.sourceIds)),
    ...engine.snapshot.flatMap((c) => c.sourceIds),
    ...engine.debtComposition.flatMap((y) => [...y.sourceIds, ...(y.leverage?.sourceIds ?? [])]),
    ...(engine.reputation?.legalSourceId ? [engine.reputation.legalSourceId] : []),
  ])];
}

/** Red alert at the top of page 1 when any engine check failed (Ashley: failed checks show at the top). */
export function EngineCheckAlert({ engine }: { engine?: EngineMemoExtras }) {
  const failed = engine?.checks.filter((c) => !c.passed) ?? [];
  if (!failed.length) return null;
  return <div className="engine-alert" role="alert"><b>Check failed</b>{failed.map((c) => <span key={`${c.name}-${c.period}`}>{c.name.replace(/_/g, " ")} · {c.period} · {humanizeDetail(c.detail)}</span>)}</div>;
}

const SENIORITY_CLASS: Record<string, string> = { senior: "seg-senior", subordinated: "seg-junior", junior: "seg-junior" };

export default function EngineCreditDetail({ memo }: { memo: Memo }) {
  const engine = memo.engine;
  if (!engine) return null;
  const short = (p: string) => p;
  const groups = [...new Set(engine.table.map((row) => row.group))];
  const debtMax = Math.max(1, ...engine.debtComposition.map((y) => y.total ?? 0));
  const passed = engine.checks.filter((c) => c.passed).length;
  const rep = engine.reputation;

  return <>
    <div className="dossier-section-title"><span>07 / CREDIT DETAIL · 10-K FISCAL YEARS</span><p>Amber = estimated · n.m. = not meaningful</p></div>
    <table className="engine-table">
      <thead><tr><th />{engine.columns.map((p) => <th key={p} title={engine.labels[p]}>{short(p)}</th>)}</tr></thead>
      {groups.map((group) => <tbody key={group}>
        <tr className="engine-group"><td colSpan={engine.columns.length + 1}>{group}</td></tr>
        {engine.table.filter((row) => row.group === group).map((row) => <tr key={row.key}>
          <th scope="row">{row.label}</th>
          {row.cells.map((cell) => <td key={cell.period} className={cell.status === "estimated" ? "engine-estimated" : cell.status !== "ok" ? "engine-na" : ""}
            title={[cell.formula, cell.reason, cell.flags.join(", ").replace(/_/g, " ")].filter(Boolean).join(" · ")}>
            {formatCell(cell, row.key)}{cell.value !== null && cell.sourceIds.length > 0 && <Cite ids={cell.sourceIds} sources={memo.sources} />}
          </td>)}
        </tr>)}
      </tbody>)}
    </table>

    {engine.snapshot.length > 0 && <div className="engine-snapshot">{engine.snapshot.map((item) => <div key={item.key} className={item.status === "estimated" ? "engine-estimated" : ""} title={[item.formula, item.reason].filter(Boolean).join(" · ")}>
      <span>{item.label}</span><strong>{formatCell(item, item.key)}</strong><small>{item.period}<Cite ids={item.sourceIds} sources={memo.sources} /></small>
    </div>)}</div>}

    <div className="engine-two-up">
      <section className="dossier-panel" aria-label="Debt by seniority">
        <div className="dossier-panel-head"><div><span>08 / DEBT &amp; LEVERAGE</span><h3>Debt split and leverage by year</h3></div><span className="panel-period">10-K XBRL</span></div>
        {engine.debtComposition.length ? engine.debtComposition.map((year) => <div className="engine-debt-row" key={year.label}>
          <span>{year.label}{debtNotes(year) && <i className="engine-debt-info" title={debtNotes(year)} aria-label={debtNotes(year)}>ⓘ</i>}</span>
          {year.status === "ok" && year.total ? <div className="engine-debt-track" style={{ width: `${Math.max(8, year.total / debtMax * 100)}%` }}>
            {year.segments.filter((s) => (s.value ?? 0) > 0).map((s, i) => <i key={`${s.name}-${i}`} className={SENIORITY_CLASS[s.seniority ?? ""] ?? "seg-unstated"} style={{ width: `${(s.value as number) / positiveSum(year.segments) * 100}%` }}
              title={`${s.name}: ${money(s.value as number)} · seniority ${s.seniority ?? "not stated"}${s.secured === true ? " · secured" : s.secured === false ? " · unsecured" : ""}\n${s.instruments.map((x) => `${x.name}${x.value != null ? ` ${money(x.value)}` : ""}`).join("\n")}`} />)}
          </div> : <em className="engine-na">Not split{year.reason ? ` · ${year.reason}` : ""}</em>}
          <b>{year.total ? money(year.total) : ""}<Cite ids={year.sourceIds} sources={memo.sources} /></b>
          {year.leverage && (year.leverage.gross || year.leverage.net) ? <small className="engine-debt-leverage">Leverage {[year.leverage.gross && `${year.leverage.gross.value.toFixed(2)}× gross`, year.leverage.net && `${year.leverage.net.value.toFixed(2)}× net`].filter(Boolean).join(" · ")}{year.leverage.gross?.estimated || year.leverage.net?.estimated ? " (est.)" : ""} <Cite ids={year.leverage.sourceIds} sources={memo.sources} /></small> : null}
          {year.status === "ok" && year.total ? <small>{year.segments.filter((s) => (s.value ?? 0) !== 0).map((s) => (s.value as number) < 0 ? `${s.name} −${money(-(s.value as number))}` : `${s.seniority === "senior" ? "Senior" : s.seniority === "junior" ? "Subordinated" : "Not stated"}: ${s.name} ${money(s.value as number)}`).join(" · ")}</small> : null}
        </div>) : <p className="dossier-empty-data">N/A · The engine produced no debt split.</p>}
        <div className="engine-legend"><span><i className="seg-senior" /> Senior</span><span><i className="seg-junior" /> Subordinated</span><span><i className="seg-unstated" /> Seniority not stated</span></div>
      </section>

      <section className="dossier-panel" aria-label="Reputation">
        <div className="dossier-panel-head"><div><span>09 / REPUTATION</span><h3>Legal &amp; news (90 days)</h3></div><span className="panel-period">{rep?.asOf}</span></div>
        {rep ? <>
          <p className="engine-rep-level"><b className={`rep-${(rep.level ?? "none").toLowerCase()}`}>{rep.level ?? "Not rated"}</b>{rep.sentiment && <b className={`rep-sent-${rep.sentiment.toLowerCase()}`}>{rep.sentiment} sentiment</b>}{rep.legalSourceId && <>10-K Item 3 <Cite ids={[rep.legalSourceId]} sources={memo.sources} /></>}</p>
          <p className="engine-rep-summary">{rep.summarized ? rep.summary : "No model summary (Gemini key not set or call failed). Headlines below are unclassified."}</p>
          <ul className="engine-headlines">{rep.headlines.slice(0, 4).map((h) => <li key={h.sourceId}><span>{h.date}</span>{h.tag && h.tag !== "-" && <em>{h.tag}</em>}<a href={memo.sources.find((s) => s.id === h.sourceId)?.url} target="_blank" rel="noreferrer">{h.title}</a></li>)}</ul>
        </> : <p className="dossier-empty-data">N/A · reputation.py did not run for this memo.</p>}
      </section>
    </div>

    <p className="dossier-method">{passed}/{engine.checks.length} engine checks passed{engine.checks.some((c) => !c.passed) ? " (failures shown on page 1)" : ""}. Annual credit figures come from 10-K filings; 10-Q filings support the quarterly revenue chart and latest-quarter revenue box. FCCR and leverage are screening ratios, not covenant calculations. {engine.excerptCount} filing excerpts were available to the narrative writer.{engine.pipeline.failedSteps.length ? ` Pipeline steps not completed: ${engine.pipeline.failedSteps.join(", ")}.` : ""}</p>
  </>;
}
