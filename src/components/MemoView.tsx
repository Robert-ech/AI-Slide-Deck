"use client";

import type { FinancialFact, Memo, Metric, Source, TrendPoint } from "@/lib/types";
// Local integration (docs/INTEGRATION.md): page 3 and the check alert come from Daksh's metrics engine.
import EngineCreditDetail, { EngineCheckAlert, engineCitedSourceIds } from "./EngineCreditDetail";

function money(value: number | null): string {
  if (value === null) return "N/A";
  if (Math.abs(value) >= 1e12) return `$${(value / 1e12).toFixed(2)}T`;
  if (Math.abs(value) >= 1e9) return `$${(value / 1e9).toFixed(1)}B`;
  if (Math.abs(value) >= 1e6) return `$${(value / 1e6).toFixed(1)}M`;
  return `$${value.toLocaleString()}`;
}

function metricValue(metric?: Metric): string {
  if (!metric || metric.value === null) return "N/A";
  if (metric.unit === "USD") return money(metric.value);
  if (metric.unit === "percent") return `${metric.value.toFixed(1)}%`;
  if (metric.unit === "days") return `${metric.value.toFixed(1)} days`;
  return `${metric.value.toFixed(2)}×`;
}

function excerpt(text: string, maxLength = 250): string {
  const compact = text.replace(/\s+/g, " ").trim();
  if (compact.length <= maxLength) return compact;
  const wordEnd = compact.lastIndexOf(" ", maxLength);
  return `${compact.slice(0, wordEnd > maxLength * .6 ? wordEnd : maxLength)}…`;
}

function factSources(ids: string[], facts: FinancialFact[]): string[] {
  const byId = new Map(facts.map((fact) => [fact.id, fact.sourceId]));
  return [...new Set(ids.map((id) => byId.get(id)).filter((id): id is string => Boolean(id)))];
}

function Citation({ ids, sources }: { ids: string[]; sources: Source[] }) {
  const matches = [...new Set(ids)].map((id) => sources.find((source) => source.id === id)).filter((source): source is Source => Boolean(source));
  if (!matches.length || matches.length !== new Set(ids).size) return <span className="dossier-uncited">Source review needed</span>;
  return <span className="dossier-citations">{matches.map((source) => <a href={source.url} target="_blank" rel="noreferrer" key={source.id} title={source.title} aria-label={`Source ${sources.indexOf(source) + 1}: ${source.title}`}>[{sources.indexOf(source) + 1}]</a>)}</span>;
}

function QuarterlyRevenue({ quarters, max, sourceIds, sources }: { quarters: TrendPoint[]; max: number; sourceIds: string[]; sources: Source[] }) {
  const base = 96, top = 14, slot = 288 / quarters.length, width = Math.min(26, slot * 0.62);
  return <figure className="dossier-quarterly" style={{ margin: "4px 0 10px" }} aria-label={`Quarterly revenue: ${quarters.map((q) => `${q.period} ${money(q.revenue)}`).join("; ")}`}>
    <figcaption style={{ fontSize: 7.5, fontWeight: 800, letterSpacing: ".12em", color: "#6f867d", display: "flex", gap: 6, alignItems: "baseline" }}><span>QUARTERLY REVENUE</span><Citation ids={sourceIds} sources={sources} /></figcaption>
    <svg viewBox="0 0 300 112" role="img" style={{ display: "block", width: "100%", height: "auto", overflow: "visible" }}>
      <path d={`M4 ${base}H296`} stroke="#bccdc1" strokeWidth={1} fill="none" />
      {quarters.map((q, i) => {
        const h = Math.max(2, (q.revenue ?? 0) / max * (base - top)), x = 6 + slot * (i + 0.5);
        return <g key={q.period}>
          <rect x={x - width / 2} y={base - h} width={width} height={h} fill={i === quarters.length - 1 ? "#2a6670" : "#9db8b3"} />
          <text x={x} y={base - h - 3} textAnchor="middle" fontSize={6.5} fontWeight={700} fill="#2f4f4a">{money(q.revenue)}</text>
          <text x={x} y={base + 9} textAnchor="middle" fontSize={6.5} fontWeight={700} fill="#788c82">{q.period.replace(" FY", " ’")}</text>
        </g>;
      })}
    </svg>
  </figure>;
}

function PageFrame({ memo, page, title, children, total = 2 }: { memo: Memo; page: 1 | 2 | 3; title: string; children: React.ReactNode; total?: number }) {
  return <article className={`dossier-page${memo.engine ? " has-engine" : ""}`} aria-label={`Memo page ${page}: ${title}`}>
    <header className="dossier-head">
      <div className="dossier-head-main"><div><h2>{title}{/* company logo (FMP) once, right of the page 1 title (Ashley, Meeting 10) */}{page === 1 && memo.engine?.logo ? <img className="engine-logo" src={memo.engine.logo} alt={`${memo.company.name} logo`} /> : null}</h2><p>{memo.company.name} <span>·</span> {memo.company.ticker} <span>·</span> {memo.periodLabel}</p></div><div className="dossier-head-side"><strong>{page}<span>/0{total}</span></strong></div></div>
    </header>
    <div className="dossier-page-body">{children}</div>
    <footer className="dossier-foot"><span /><span>{memo.company.ticker} / 0{page}</span></footer>
  </article>;
}

export default function MemoView({ memo }: { memo: Memo }) {
  const byId = new Map(memo.metrics.map((metric) => [metric.id, metric]));
  const slots = [
    { label: "Revenue", metric: byId.get("revenue") },
    { label: "Gross margin", metric: byId.get("gross-margin") },
    { label: byId.get("ebitda")?.status === "reported" ? "Reported EBITDA" : "Est. EBITDA", metric: byId.get("ebitda") },
    { label: "Cash", metric: byId.get("cash") },
    { label: "Debt", metric: byId.get("debt") },
    { label: "Gross leverage", metric: byId.get("leverage") },
    // FCCR is a regular key measure (Ashley, Meeting 10: no highlighted box, it does not deserve that much attention)
    { label: "Fixed charge coverage", metric: byId.get("fccr") },
  ];
  const availableSlots = slots.filter(({ metric }) => metric?.value != null);
  const annual = memo.annualTrends.slice(-3).filter((point) => point.revenue !== null);
  const maxRevenue = Math.max(1, ...annual.map((point) => point.revenue ?? 0));
  const marginSourceIds = factSources(annual.flatMap((point) => [...(point.grossProfitFactIds ?? []), ...(point.grossMarginBaseFactIds ?? [])]), memo.facts);
  const completeMarginTrend = annual.length >= 2 && annual.every((point) => point.grossMargin != null && (point.grossProfitFactIds?.length ?? 0) > 0 && (point.grossMarginBaseFactIds?.length ?? 0) > 0);
  const marginValues = annual.map((point) => point.grossMargin ?? 0);
  const marginFloor = Math.floor(Math.min(...marginValues) - 1);
  const marginCeiling = Math.ceil(Math.max(...marginValues) + 1);
  // Revenue as vertical bars (zero baseline); gross margin as a line drawn across the bars on its own scale, values labelled.
  const CHART = { base: 132, barTop: 18, lineTop: 48, lineBottom: 80 };
  const slot = 276 / Math.max(1, annual.length);
  const revenueBars = annual.map((point, index) => {
    const height = Math.max(2, (point.revenue ?? 0) / maxRevenue * (CHART.base - CHART.barTop));
    const marginY = completeMarginTrend
      ? CHART.lineBottom - ((point.grossMargin! - marginFloor) / Math.max(1, marginCeiling - marginFloor)) * (CHART.lineBottom - CHART.lineTop)
      : 0;
    return { point, x: 12 + slot * (index + 0.5), width: Math.min(56, slot * 0.58), height, marginY };
  });
  const maturity = memo.debtMaturities?.reviewed && memo.sources.some((source) => source.id === memo.debtMaturities?.sourceId) ? memo.debtMaturities : null;
  const maturityBuckets = maturity?.buckets.filter((bucket) => [bucket.senior, bucket.junior, bucket.unclassified].some((value) => value !== null)) ?? [];
  const maturityMaximum = Math.max(1, ...maturityBuckets.map((bucket) => (bucket.senior ?? 0) + (bucket.junior ?? 0) + (bucket.unclassified ?? 0)));
  const ratings = memo.creditRatings?.filter((rating) => rating.reviewed && memo.sources.some((source) => source.id === rating.sourceId)) ?? [];
  const trends = memo.googleTrends?.reviewed && memo.sources.some((source) => source.id === memo.googleTrends?.sourceId) ? memo.googleTrends : null;
  const trendPoints = trends?.points ?? [];
  const usableTrendPoints = trendPoints.filter((point) => point.interest !== null);
  const trendSegments: string[][] = [];
  trendPoints.forEach((point, index) => {
    if (point.interest === null) return;
    if (index === 0 || trendPoints[index - 1].interest === null) trendSegments.push([]);
    const x = 4 + index * (152 / Math.max(1, trendPoints.length - 1));
    const y = 45 - point.interest * .4;
    trendSegments.at(-1)?.push(`${x},${y}`);
  });
  // Quarterly revenue (Ashley: a quarterly revenue chart next to the quarterly explanation; revenue only, no growth)
  const quarters = memo.quarterlyTrends.filter((q) => q.revenue !== null).slice(-8);
  const quarterMax = Math.max(1, ...quarters.map((q) => q.revenue ?? 0));
  const quarterSourceIds = factSources(quarters.flatMap((q) => q.revenueFactIds), memo.facts);
  const latestQuarterSourceIds = factSources(quarters.at(-1)?.revenueFactIds ?? [], memo.facts);
  const performance = memo.insights.filter((insight) => ["performance", "context"].includes(insight.kind));
  const growth = memo.insights.filter((insight) => insight.kind === "growth");
  const industryInsights = memo.insights.filter((insight) => insight.kind === "industry");
  const lendingView = memo.insights.find((insight) => insight.kind === "lending");
  const filedRating = memo.insights.find((insight) => insight.kind === "rating");
  const credit = memo.insights.filter((insight) => ["credit", "risk"].includes(insight.kind));
  const datedPublicEvidence = memo.sources.filter((source) => ["public-news", "company-release", "earnings-transcript"].includes(source.kind) && source.access === "public" && source.publishedAt).slice(0, 2);
  const industrySource = memo.industry && memo.sources.find((source) => source.id === memo.industry?.sourceId);
  const citedIds = new Set([
    ...availableSlots.flatMap(({ metric }) => metric ? factSources(metric.inputFactIds, memo.facts) : []),
    ...factSources(annual.flatMap((point) => point.revenueFactIds), memo.facts),
    ...marginSourceIds,
    ...(quarters.length >= 4 ? quarterSourceIds : []),
    ...(maturity ? [maturity.sourceId, ...(maturity.senioritySourceId ? [maturity.senioritySourceId] : [])] : []),
    ...ratings.map((rating) => rating.sourceId),
    ...(trends ? [trends.sourceId] : []),
    ...memo.insights.flatMap((insight) => insight.evidenceIds),
    ...datedPublicEvidence.map((source) => source.id),
    ...(industrySource ? [industrySource.id] : []),
    ...engineCitedSourceIds(memo.engine),
    ...(memo.company.descriptionSourceId ? [memo.company.descriptionSourceId] : []),
  ]);
  const pageCount = memo.engine ? 3 : 2;
  const citedSources = memo.sources.filter((source) => citedIds.has(source.id));

  return <div className="dossier-preview" id="print-memo">
    <PageFrame memo={memo} page={1} title="Financial position" total={pageCount}>
      {memo.company.description && memo.company.descriptionSourceId && <section className="dossier-overview" aria-label="Business overview"><span>BUSINESS OVERVIEW{memo.company.industry && <small className="dossier-industry">{memo.company.industry}{memo.company.sic ? ` · SIC ${memo.company.sic}` : ""}</small>}</span><p>{memo.company.description} <Citation ids={[memo.company.descriptionSourceId]} sources={memo.sources} /></p></section>}
      {lendingView && <section className="dossier-lending" aria-label="Lending view"><span>LENDING VIEW</span><p>{lendingView.text} <Citation ids={lendingView.evidenceIds} sources={memo.sources} /></p></section>}
      <EngineCheckAlert engine={memo.engine} />
      <div className="dossier-section-title"><span>01 / KEY MEASURES</span></div>
      <div className={`dossier-metric-grid${availableSlots.length > 6 ? " is-wide" : ""}`}>{availableSlots.map(({ label, metric }) => <div className={`dossier-metric${metric?.status === "estimated" ? " engine-estimated" : ""}`} key={label}>
        <span>{label}</span><strong>{metricValue(metric)}</strong><small>{metric?.period}</small>
        {metric && <Citation ids={factSources(metric.inputFactIds, memo.facts)} sources={memo.sources} />}
      </div>)}</div>
      <div className="dossier-chart-grid">
        {annual.length > 0 && <section className="dossier-panel revenue-panel" aria-label="Annual revenue and gross margin trend"><div className="dossier-panel-head"><div><span>02 / OPERATING TREND</span><h3>{completeMarginTrend ? "Revenue & gross margin" : "Revenue trend"}</h3></div><span className="panel-period">ANNUAL</span></div>
          <div className="dossier-revenue-combo"><svg viewBox="0 0 300 148" role="img" aria-label={`Revenue${completeMarginTrend ? " and gross margin" : ""}: ${annual.map((point) => `${point.period} ${money(point.revenue)}${completeMarginTrend ? `, ${point.grossMargin!.toFixed(1)} percent` : ""}`).join("; ")}`}>
            <path d={`M4 ${CHART.base}H296`} className="combo-axis" />
            {revenueBars.map(({ point, x, width, height }) => <g key={point.end}>
              <rect x={x - width / 2} y={CHART.base - height} width={width} height={height} className="combo-bar" />
              <text x={x} y={CHART.base - 7} textAnchor="middle" className="combo-bar-value">{money(point.revenue)}</text>
              <text x={x} y={CHART.base + 12} textAnchor="middle" className="combo-year">{point.period}</text>
            </g>)}
            {completeMarginTrend && <>
              <polyline points={revenueBars.map(({ x, marginY }) => `${x},${marginY}`).join(" ")} className="combo-line" />
              {revenueBars.map(({ point, x, marginY }) => <g key={`m-${point.end}`}>
                <circle cx={x} cy={marginY} r="2.6" className="combo-point" />
                <rect x={x - 14} y={marginY - 17} width="28" height="11" rx="2" className="combo-line-tag" />
                <text x={x} y={marginY - 9} textAnchor="middle" className="combo-line-value">{point.grossMargin!.toFixed(1)}%</text>
              </g>)}
            </>}
          </svg></div>
          <div className="dossier-chart-legend"><span><i className="legend-swatch" /> Revenue <Citation ids={factSources(annual.flatMap((point) => point.revenueFactIds), memo.facts)} sources={memo.sources} /></span>{completeMarginTrend && <span><i className="legend-line" /> Gross margin <Citation ids={marginSourceIds} sources={memo.sources} /></span>}</div>
        </section>}
        {maturityBuckets.length > 0 && <section className="dossier-panel maturity-panel" aria-label="Debt maturity schedule"><div className="dossier-panel-head"><div><span>03 / DEBT PROFILE</span><h3>Debt maturities</h3></div><span className="panel-period">{maturity?.asOf}</span></div>
          <div className="dossier-maturity-bars">{maturityBuckets.map((bucket, index) => {
            const total = (bucket.senior ?? 0) + (bucket.junior ?? 0) + (bucket.unclassified ?? 0);
            const height = total === 0 ? 0 : Math.max(4, total / maturityMaximum * 74);
            return <div className="dossier-maturity-bucket" key={`${bucket.label}-${index}`} title={`${bucket.label}: ${money(total * 1e6)} scheduled principal`}><b>{money(total * 1e6)}</b><div className="dossier-maturity-stack" style={{ height: `${height}px` }}>
              {bucket.unclassified !== null && bucket.unclassified > 0 && <i className="maturity-unclassified" style={{ height: `${bucket.unclassified / total * 100}%` }} />}
              {bucket.junior !== null && bucket.junior > 0 && <i className="maturity-junior" style={{ height: `${bucket.junior / total * 100}%` }} />}
              {bucket.senior !== null && bucket.senior > 0 && <i className="maturity-senior" style={{ height: `${bucket.senior / total * 100}%` }} />}
            </div><span>{bucket.label}</span></div>;
          })}</div><div className="dossier-maturity-legend"><span><i className="maturity-senior" /> Senior</span><span><i className="maturity-junior" /> Junior</span><span><i className="maturity-unclassified" /> Unclassified</span></div><p className="dossier-panel-note">{maturity!.basis} · USD millions <Citation ids={[maturity!.sourceId]} sources={memo.sources} />{maturity!.note && <span className="dossier-maturity-note">{maturity!.note}</span>}{maturity!.seniorityNote && maturity!.senioritySourceId && <span className="dossier-maturity-note">{maturity!.seniorityNote} <Citation ids={[maturity!.senioritySourceId]} sources={memo.sources} /></span>}</p>
        </section>}
      </div>
      {trends && usableTrendPoints.length >= 2 && <section className="dossier-panel trends-panel" aria-label="Google Trends search interest"><div><span>04 / EXTERNAL SIGNAL</span><h3>Google search interest</h3><p>Query “{trends.query}” · {trends.geography} · {trends.periodStart} to {trends.periodEnd} · retrieved {trends.retrievedAt}. Relative search interest, indexed 0–100. <Citation ids={[trends.sourceId]} sources={memo.sources} /></p></div>
        <div className="dossier-trends-chart"><svg viewBox="0 0 160 50" role="img" aria-label={`Google Trends search interest for ${trends.query}, ${trends.periodStart} to ${trends.periodEnd}`}><path d="M4 45H156M4 25H156M4 5H156" className="trend-grid" />{trendSegments.map((segment, index) => segment.length > 1 ? <polyline points={segment.join(" ")} className="trend-data" key={index} /> : <circle cx={segment[0]?.split(",")[0]} cy={segment[0]?.split(",")[1]} r="2" className="trend-point" key={index} />)}</svg><div><span>{trends.periodStart}</span><span>{trends.periodEnd}</span></div></div>
      </section>}
      {ratings.length === 0 && filedRating && <div className="dossier-rating-row"><span>CREDIT RATING</span><p><strong>{filedRating.text}</strong> <Citation ids={filedRating.evidenceIds} sources={memo.sources} /></p></div>}{ratings.length > 0 && <div className="dossier-rating-row"><span>CREDIT RATING</span>{ratings.slice(0, 2).map((rating, index) => <p key={`${rating.agency}-${rating.scope}-${index}`}><strong>{rating.agency} {rating.rating}</strong> · {rating.scope} · {rating.asOf} <Citation ids={[rating.sourceId]} sources={memo.sources} /></p>)}</div>}
    </PageFrame>
    <PageFrame memo={memo} page={2} title="Business perspective" total={pageCount}>
      <div className="dossier-section-title"><span>05 / ANALYST READOUT</span></div>
      <div className="dossier-narrative-grid">
        <section className="dossier-narrative-section"><span>01</span><h3>Performance &amp; drivers</h3>{quarters.length >= 4 && <QuarterlyRevenue quarters={quarters} max={quarterMax} sourceIds={latestQuarterSourceIds} sources={memo.sources} />}{performance.length ? performance.map((insight) => <p key={insight.id}>{insight.text} <Citation ids={insight.evidenceIds} sources={memo.sources} /></p>) : <p>N/A · A source-backed explanation of revenue changes is pending.</p>}</section>
        <section className="dossier-narrative-section"><span>02</span><h3>Credit view &amp; risks</h3>{credit.length ? credit.map((insight) => <p key={insight.id}>{insight.text} <Citation ids={insight.evidenceIds} sources={memo.sources} /></p>) : <p>N/A · Source-backed credit and risk observations are pending.</p>}</section>
      </div>
      <div className="dossier-followup"><div><h3>Growth signals</h3></div><div>{growth.length ? growth.map((insight) => <p key={insight.id}>{insight.text} <Citation ids={insight.evidenceIds} sources={memo.sources} /></p>) : <p>N/A · No source-backed opportunity or growth signal has been reviewed. Test commercial upside separately before drawing a conclusion.</p>}</div></div>
      <div className="dossier-context-grid"><section><span>INDUSTRY CONTEXT</span>{memo.industry && industrySource && (industrySource.access === "licensed" || industrySource.reviewed === true) ? <p>{excerpt(memo.industry.summary)} <Citation ids={[industrySource.id]} sources={memo.sources} /><small>Summary excerpt · {industrySource.access === "licensed" ? "licensed reference, local use only" : "public reference"}{memo.industry.publicationDate ? ` · ${memo.industry.publicationDate}` : ""}</small></p> : industryInsights.length ? industryInsights.map((insight) => <p key={insight.id}>{insight.text} <Citation ids={insight.evidenceIds} sources={memo.sources} /></p>) : <p>N/A · {memo.industry ? "Public industry source awaits analyst review." : "No attributable industry analysis has been added."}</p>}</section><section><span>DATED PUBLIC EVIDENCE</span>{datedPublicEvidence.length ? datedPublicEvidence.map((source) => <p key={source.id}>{source.publishedAt} · {source.title} <Citation ids={[source.id]} sources={memo.sources} />{source.reviewed !== true && <small>Source review pending</small>}</p>) : <p>N/A · No dated public news or company release has been added.</p>}</section></div>
      <section className="dossier-source-section is-compact"><div className="dossier-section-title"><span>06 / SOURCES</span></div><ol>{citedSources.map((source) => <li key={source.id}><span>[{memo.sources.indexOf(source) + 1}]</span><a href={source.url} target="_blank" rel="noreferrer">{source.title}</a><small>{source.publishedAt ?? "Date N/A"} · {source.access}</small></li>)}</ol>{!citedSources.length && <p className="dossier-empty-data">N/A · No valid source references are attached.</p>}</section>
    </PageFrame>
    {memo.engine && <PageFrame memo={memo} page={3} title="Credit detail" total={3}><EngineCreditDetail memo={memo} /></PageFrame>}
  </div>;
}
