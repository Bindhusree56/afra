import React from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  AlertTriangle,
  Download,
  ExternalLink,
  FileCode2,
  FileText,
  ShieldCheck,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { formatCompact, formatNum, formatPct } from '../lib/format'

export default function ReportViewer({ run }) {
  if (!run) {
    return (
      <div className="bg-card border border-sage-border rounded-lg p-10 text-center text-sm text-forest">
        Run an autonomous research query or select a completed run from history to inspect the full report,
        charts, conflicts, and export options.
      </div>
    )
  }

  const rjson = run.report_json || {}
  const quote = rjson.quote || run.synthesis?.quote || {}
  const ratios = rjson.ratios || run.synthesis?.ratios || {}
  const tech = rjson.technical || run.synthesis?.technical || {}
  const peers = rjson.peers?.peers || run.synthesis?.peers?.peers || []
  const conflicts = run.conflicts || rjson.conflicts || []
  const citations = run.citations || rjson.citations || []
  const priceSeries = tech.price_series || []

  const peerChartData = peers.map((p) => ({
    ticker: p.ticker,
    PE: p.trailing_pe ?? 0,
    NetMargin: p.net_margin_pct ?? 0,
  }))

  const apiBase = ''

  return (
    <div className="space-y-5">
      {/* Header & Exports */}
      <div className="bg-card border border-sage-border rounded-lg p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 mb-1.5">
            <span className="font-mono text-xs px-2 py-0.5 rounded bg-sage text-[#F7F9F6] font-semibold">
              {(run.tickers || []).join(' · ')}
            </span>
            <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-canvas border border-sage-border text-charcoal">
              {rjson.stance || run.synthesis?.stance || 'Analyzed'}
            </span>
            {conflicts.length > 0 && (
              <span className="inline-flex items-center gap-1 font-mono text-[11px] px-2 py-0.5 rounded bg-amberalert/15 border border-amberalert/40 text-amberalert font-medium">
                <AlertTriangle className="w-3 h-3" />
                {conflicts.length} Conflict{conflicts.length > 1 ? 's' : ''} Resolved
              </span>
            )}
            {run.eval_scorecard?.overall_score != null && (
              <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-sage-soft text-charcoal font-semibold">
                ZT Eval: {Number(run.eval_scorecard.overall_score).toFixed(1)}/100
              </span>
            )}
          </div>
          <h2 className="text-base sm:text-lg font-semibold text-charcoal break-words">
            {rjson.headline || run.query}
          </h2>
          <p className="text-[11px] font-mono text-forest mt-1">
            run_id: {run.run_id} · planner: {run.planner_mode} · {citations.length} citations
          </p>
        </div>

        <div className="flex flex-wrap gap-2 shrink-0">
          <a
            href={`${apiBase}/api/runs/${run.run_id}/export/markdown`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded border border-sage-border bg-canvas hover:bg-sage-soft text-xs font-mono text-charcoal transition-colors"
          >
            <FileCode2 className="w-3.5 h-3.5" />
            Markdown
          </a>
          <a
            href={`${apiBase}/api/runs/${run.run_id}/export/html`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded border border-sage-border bg-canvas hover:bg-sage-soft text-xs font-mono text-charcoal transition-colors"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            HTML
          </a>
          <a
            href={`${apiBase}/api/runs/${run.run_id}/export/pdf`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-sage hover:bg-sage-dark text-[#F7F9F6] text-xs font-mono transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            PDF
          </a>
        </div>
      </div>

      {/* Key Metrics Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {[
          { label: 'Spot Price', val: quote.current_price != null ? `$${Number(quote.current_price).toFixed(2)}` : 'N/A', sub: `52W: $${quote.fifty_two_week_low ?? '—'}–$${quote.fifty_two_week_high ?? '—'}` },
          { label: 'Market Cap', val: formatCompact(quote.market_cap), sub: `Beta ${formatNum(quote.beta)}` },
          { label: 'Trailing P/E', val: formatNum(ratios.trailing_pe, 'x'), sub: `EV/EBITDA ${formatNum(ratios.ev_to_ebitda, 'x')}` },
          { label: 'Net Margin / ROE', val: formatPct(ratios.net_margin_pct), sub: `ROE ${formatPct(ratios.roe_pct)}` },
        ].map((kpi) => (
          <div key={kpi.label} className="bg-card border border-sage-border rounded-lg p-3.5">
            <div className="text-[10px] font-mono uppercase tracking-wider text-forest">{kpi.label}</div>
            <div className="text-lg sm:text-xl font-semibold font-mono text-charcoal mt-1">{kpi.val}</div>
            <div className="text-[11px] font-mono text-forest/80 mt-0.5 truncate">{kpi.sub}</div>
          </div>
        ))}
      </div>

      {/* Charts Row (Strictly Duochromatic Sage & Charcoal) */}
      {(priceSeries.length > 0 || peerChartData.length > 0) && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {priceSeries.length > 0 && (
            <div className="bg-card border border-sage-border rounded-lg p-4">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-xs font-mono uppercase tracking-wider font-semibold text-charcoal">
                  1Y Price vs SMA 50
                </h3>
                <span className="text-[11px] font-mono text-forest">
                  RSI-14: {formatNum(tech.rsi_14)}
                </span>
              </div>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={priceSeries}>
                    <CartesianGrid stroke="#C5CFC2" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="date" tick={{ fontSize: 10, fill: '#4A5A50' }} minTickGap={28} />
                    <YAxis domain={['auto', 'auto']} tick={{ fontSize: 10, fill: '#4A5A50' }} width={48} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#EEF1EC',
                        borderColor: '#789575',
                        fontSize: '12px',
                        color: '#303B3B',
                      }}
                    />
                    <Line type="monotone" dataKey="close" stroke="#303B3B" strokeWidth={2} dot={false} name="Close" />
                    <Line type="monotone" dataKey="sma50" stroke="#789575" strokeWidth={1.6} strokeDasharray="4 3" dot={false} name="SMA 50" />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {peerChartData.length > 0 && (
            <div className="bg-card border border-sage-border rounded-lg p-4">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-xs font-mono uppercase tracking-wider font-semibold text-charcoal">
                  Peer Multiple & Margin Matrix
                </h3>
                <span className="text-[11px] font-mono text-forest">P/E vs Net Margin %</span>
              </div>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={peerChartData}>
                    <CartesianGrid stroke="#C5CFC2" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="ticker" tick={{ fontSize: 11, fill: '#303B3B' }} />
                    <YAxis tick={{ fontSize: 10, fill: '#4A5A50' }} width={42} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#EEF1EC',
                        borderColor: '#789575',
                        fontSize: '12px',
                        color: '#303B3B',
                      }}
                    />
                    <Bar dataKey="PE" fill="#789575" radius={[4, 4, 0, 0]} name="Trailing P/E" />
                    <Bar dataKey="NetMargin" fill="#303B3B" radius={[4, 4, 0, 0]} name="Net Margin %" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Conflict Audit Highlight Card */}
      {conflicts.length > 0 && (
        <div className="bg-card border border-amberalert/45 rounded-lg overflow-hidden">
          <div className="px-4 py-2.5 bg-amberalert/10 border-b border-amberalert/30 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amberalert" />
            <h3 className="text-xs font-mono uppercase tracking-wider font-semibold text-amberalert">
              Data Conflict Audit Log ({conflicts.length})
            </h3>
          </div>
          <div className="divide-y divide-sage-border/60">
            {conflicts.map((c, idx) => (
              <div key={idx} className="p-3.5 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold text-charcoal">
                    {c.metric} ({c.ticker}) —{' '}
                    <span className="font-mono text-amberalert">Δ {Number(c.delta_pct).toFixed(2)}%</span>
                  </div>
                  <p className="text-forest mt-0.5 leading-relaxed">{c.resolution_rationale}</p>
                </div>
                <div className="flex flex-col items-start sm:items-end font-mono text-[11px] shrink-0">
                  <span className="inline-flex items-center gap-1 text-sage-dark font-medium">
                    <ShieldCheck className="w-3.5 h-3.5" />
                    {c.winning_source}: {Math.abs(c.winning_value) > 1000 ? formatCompact(c.winning_value) : c.winning_value}
                  </span>
                  <span className="text-forest/75">
                    vs {c.runner_up_source}: {Math.abs(c.runner_up_value) > 1000 ? formatCompact(c.runner_up_value) : c.runner_up_value}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Full Markdown Investment Memo */}
      <div className="bg-card border border-sage-border rounded-lg p-5 sm:p-7">
        <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-forest mb-4 pb-2 border-b border-sage-border">
          <FileText className="w-3.5 h-3.5 text-sage-dark" />
          Audited Investment Research Report
        </div>
        <article className="afra-markdown">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{run.report_markdown || ''}</ReactMarkdown>
        </article>
      </div>
    </div>
  )
}
