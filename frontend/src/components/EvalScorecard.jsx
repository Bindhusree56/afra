import React from 'react'
import { Award, BarChart3, Play } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

export default function EvalScorecard({ activeScorecard, benchmarkSummary, onRunBenchmark, runningBenchmark }) {
  const scorecard = activeScorecard || null
  const pillars = scorecard?.pillars ? Object.entries(scorecard.pillars) : []

  const pillarChartData = pillars.map(([key, p]) => ({
    key,
    name: p.label.split(' ')[0],
    fullLabel: p.label,
    score: Number(p.score || 0),
  }))

  const benchRows = benchmarkSummary?.challenges || []

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-charcoal">21-Metric Evaluation & 8-Challenge Benchmark</h2>
          <p className="text-xs text-forest">
            Quantitative ZT WorkLens scoring across Accuracy, Completeness, Reasoning, Reliability & Report Quality.
          </p>
        </div>
        <button
          onClick={onRunBenchmark}
          disabled={runningBenchmark}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded bg-sage hover:bg-sage-dark disabled:opacity-60 text-[#F7F9F6] text-xs font-mono transition-colors"
        >
          <Play className="w-3.5 h-3.5" />
          {runningBenchmark ? 'Running 8 Challenges…' : 'Run All 8 Benchmarks'}
        </button>
      </div>

      {/* Active Run Scorecard */}
      {scorecard ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="bg-card border border-sage-border rounded-lg p-5 flex flex-col justify-between">
            <div>
              <div className="flex items-center gap-2 text-xs font-mono uppercase text-forest">
                <Award className="w-4 h-4 text-sage-dark" />
                Active Run ZT Score
              </div>
              <div className="mt-3 flex items-baseline gap-2">
                <span className="text-4xl font-semibold font-mono text-charcoal">
                  {Number(scorecard.overall_score).toFixed(1)}
                </span>
                <span className="text-sm font-mono text-forest">/ 100</span>
              </div>
              <div className="mt-2 inline-block px-2.5 py-0.5 rounded bg-sage text-[#F7F9F6] font-mono text-xs font-semibold">
                Grade {scorecard.grade}
              </div>
            </div>
            <div className="mt-5 pt-3 border-t border-sage-border text-xs font-mono text-forest">
              {scorecard.metric_count} metrics evaluated · {(scorecard.tickers || []).join(', ')}
            </div>
          </div>

          <div className="lg:col-span-2 bg-card border border-sage-border rounded-lg p-4">
            <div className="flex items-center gap-2 text-xs font-mono uppercase text-forest mb-2">
              <BarChart3 className="w-3.5 h-3.5 text-sage-dark" />
              Pillar Score Breakdown
            </div>
            <div className="h-48 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={pillarChartData}>
                  <CartesianGrid stroke="#C5CFC2" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#303B3B' }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: '#4A5A50' }} width={36} />
                  <Tooltip
                    formatter={(v) => [`${v}/100`, 'Score']}
                    contentStyle={{
                      backgroundColor: '#EEF1EC',
                      borderColor: '#789575',
                      fontSize: '12px',
                      color: '#303B3B',
                    }}
                  />
                  <Bar dataKey="score" fill="#789575" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      ) : (
        <div className="bg-card border border-sage-border rounded-lg p-6 text-sm text-forest">
          Complete a research run to inspect its live 21-metric scorecard, or view the saved 8-challenge benchmark below.
        </div>
      )}

      {/* Detailed 21 Metrics Grid */}
      {pillars.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {pillars.map(([pkey, pdata]) => (
            <div key={pkey} className="bg-card border border-sage-border rounded-lg overflow-hidden">
              <div className="px-4 py-2.5 bg-surface/60 border-b border-sage-border flex items-center justify-between">
                <span className="text-xs font-semibold text-charcoal">{pdata.label}</span>
                <span className="font-mono text-xs font-semibold text-sage-dark">
                  {Number(pdata.score).toFixed(1)} · {Math.round(pdata.weight * 100)}% wt
                </span>
              </div>
              <div className="divide-y divide-sage-border/60">
                {Object.entries(pdata.metrics || {}).map(([mkey, mval]) => (
                  <div key={mkey} className="px-4 py-2.5">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="font-mono text-[11px] text-charcoal">{mkey}</span>
                      <span className="font-mono font-semibold text-charcoal">{Number(mval.score).toFixed(1)}</span>
                    </div>
                    <div className="mt-1 h-1.5 w-full bg-canvas rounded overflow-hidden">
                      <div
                        className="h-full bg-sage rounded transition-all"
                        style={{ width: `${Math.min(100, Math.max(0, mval.score))}%` }}
                      />
                    </div>
                    <div className="mt-1 text-[10px] text-forest">{mval.detail}</div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 8-Challenge Benchmark Matrix */}
      <div className="bg-card border border-sage-border rounded-lg overflow-hidden">
        <div className="px-4 py-3 bg-surface/60 border-b border-sage-border flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-mono uppercase tracking-wider font-semibold text-charcoal">
            8-Challenge Progressive Benchmark Results
          </h3>
          {benchmarkSummary && (
            <span className="font-mono text-xs font-semibold text-sage-dark">
              Avg: {Number(benchmarkSummary.average_score).toFixed(2)} / 100
            </span>
          )}
        </div>
        {benchRows.length === 0 ? (
          <div className="p-6 text-center text-xs text-forest">
            No benchmark suite snapshot saved yet. Click <span className="font-mono">Run All 8 Benchmarks</span> to execute.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-canvas text-forest font-mono text-[10px] uppercase">
                  <th className="text-center px-2 py-2.5">#</th>
                  <th className="text-left px-3 py-2.5">Challenge</th>
                  <th className="text-left px-3 py-2.5">Difficulty</th>
                  <th className="text-left px-3 py-2.5">Tickers</th>
                  <th className="text-right px-3 py-2.5">Score</th>
                  <th className="text-center px-2 py-2.5">Conflicts</th>
                  <th className="text-center px-2 py-2.5">Fallbacks</th>
                  <th className="text-right px-3 py-2.5">Latency</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-sage-border/60">
                {benchRows.map((r) => (
                  <tr key={r.id} className="hover:bg-canvas/40">
                    <td className="px-2 py-2.5 text-center font-mono">{r.id}</td>
                    <td className="px-3 py-2.5 font-medium text-charcoal">{r.title}</td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-forest">{r.difficulty}</td>
                    <td className="px-3 py-2.5 font-mono text-[11px]">{(r.tickers || []).join(', ')}</td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold text-sage-dark">
                      {Number(r.overall_score).toFixed(1)} ({r.grade})
                    </td>
                    <td className={`px-2 py-2.5 text-center font-mono ${r.conflicts_count > 0 ? 'text-amberalert font-semibold' : 'text-forest'}`}>
                      {r.conflicts_count}
                    </td>
                    <td className="px-2 py-2.5 text-center font-mono text-forest">{r.fallback_recoveries}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-forest">{Number(r.latency_s).toFixed(1)}s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
