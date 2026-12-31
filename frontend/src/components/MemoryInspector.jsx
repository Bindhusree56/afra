import React, { useState } from 'react'
import { Database, Layers, Search, Cpu, AlertTriangle } from 'lucide-react'
import { formatUtcShort } from '../lib/format'

export default function MemoryInspector({ memoryData, onRefresh, onSearchVector }) {
  const [searchQuery, setSearchQuery] = useState('')
  const [vectorHits, setVectorHits] = useState(null)
  const [searching, setSearching] = useState(false)

  const handleVectorSearch = async (e) => {
    e.preventDefault()
    if (!searchQuery.trim()) return
    setSearching(true)
    try {
      const hits = await onSearchVector(searchQuery.trim())
      setVectorHits(hits)
    } finally {
      setSearching(false)
    }
  }

  const st = memoryData?.short_term || {}
  const lt = memoryData?.long_term || {}
  const ep = memoryData?.episodic || {}

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-charcoal">Three-Layer Memory Inspector</h2>
          <p className="text-xs text-forest">
            Short-term scratchpad, persistent ChromaDB vector chunks, and SQLite episodic telemetry.
          </p>
        </div>
        <button
          onClick={onRefresh}
          className="px-3 py-1.5 rounded border border-sage bg-card hover:bg-sage-soft text-xs font-mono text-charcoal transition-colors"
        >
          Refresh Memory
        </button>
      </div>

      {/* Top KPI Row */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="bg-card border border-sage-border rounded-lg p-4">
          <div className="flex items-center gap-2 text-xs font-mono text-forest uppercase">
            <Cpu className="w-3.5 h-3.5 text-sage-dark" />
            Layer 1 · Short-Term
          </div>
          <div className="mt-2 text-2xl font-semibold text-charcoal font-mono">
            {st.estimated_tokens ?? 0}
            <span className="text-xs font-normal text-forest ml-1">/ {st.token_budget ?? 12000} tok</span>
          </div>
          <div className="mt-1 text-xs text-forest">
            {st.observations?.length ?? 0} active obs · {st.compacted_count ?? 0} compacted
          </div>
        </div>

        <div className="bg-card border border-sage-border rounded-lg p-4">
          <div className="flex items-center gap-2 text-xs font-mono text-forest uppercase">
            <Layers className="w-3.5 h-3.5 text-sage-dark" />
            Layer 2 · ChromaDB Vectors
          </div>
          <div className="mt-2 text-2xl font-semibold text-charcoal font-mono">
            {lt.total_chunks ?? 0}
          </div>
          <div className="mt-1 text-xs text-forest">Persistent embedded SEC, news & report chunks</div>
        </div>

        <div className="bg-card border border-sage-border rounded-lg p-4">
          <div className="flex items-center gap-2 text-xs font-mono text-forest uppercase">
            <Database className="w-3.5 h-3.5 text-sage-dark" />
            Layer 3 · SQLite Episodic
          </div>
          <div className="mt-2 text-2xl font-semibold text-charcoal font-mono">
            {ep.total_runs ?? 0}
          </div>
          <div className="mt-1 text-xs text-forest">
            {ep.tool_stats?.length ?? 0} tools tracked · {ep.recent_conflicts?.length ?? 0} conflicts logged
          </div>
        </div>
      </div>

      {/* Vector Semantic Search */}
      <div className="bg-card border border-sage-border rounded-lg p-4">
        <form onSubmit={handleVectorSearch} className="flex flex-col sm:flex-row gap-2">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-forest/70 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Semantic search ChromaDB (e.g., supply chain risks, AI capex, revenue guidance)…"
              className="w-full pl-9 pr-3 py-2 text-sm bg-canvas border border-sage-border rounded focus:outline-none focus:border-sage text-charcoal placeholder:text-forest/60"
            />
          </div>
          <button
            type="submit"
            disabled={searching}
            className="px-4 py-2 rounded bg-sage hover:bg-sage-dark text-[#F7F9F6] text-xs font-mono font-medium transition-colors"
          >
            {searching ? 'Querying…' : 'Query Vectors'}
          </button>
        </form>

        {vectorHits && (
          <div className="mt-3 space-y-2">
            {vectorHits.length === 0 ? (
              <p className="text-xs text-forest">No matching vector chunks found.</p>
            ) : (
              vectorHits.map((hit, i) => (
                <div key={i} className="p-3 rounded bg-canvas/80 border border-sage-border/80 text-xs">
                  <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-forest mb-1">
                    <span className="px-1.5 py-0.5 rounded bg-sage-soft text-charcoal">
                      {hit.metadata?.ticker}
                    </span>
                    <span>{hit.metadata?.doc_type}</span>
                    <span>{hit.metadata?.source}</span>
                    <span className="ml-auto font-semibold text-sage-dark">
                      sim {Number(hit.similarity).toFixed(3)}
                    </span>
                  </div>
                  <p className="text-charcoal leading-relaxed">{hit.text}</p>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {/* Tool Telemetry & Recent Vector Chunks */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-card border border-sage-border rounded-lg overflow-hidden">
          <div className="px-4 py-2.5 border-b border-sage-border bg-surface/60 text-xs font-mono uppercase font-semibold text-charcoal">
            Episodic Tool Reliability & Latency
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-canvas text-forest font-mono text-[10px] uppercase">
                  <th className="text-left px-3 py-2">Tool</th>
                  <th className="text-right px-2 py-2">Calls</th>
                  <th className="text-right px-2 py-2">Success</th>
                  <th className="text-right px-3 py-2">Avg ms</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-sage-border/60">
                {(ep.tool_stats || []).map((row) => (
                  <tr key={row.tool_name}>
                    <td className="px-3 py-2 font-mono text-[11px] text-charcoal">{row.tool_name}</td>
                    <td className="px-2 py-2 text-right font-mono">{row.calls}</td>
                    <td className="px-2 py-2 text-right font-mono text-sage-dark">{row.success_rate_pct}%</td>
                    <td className="px-3 py-2 text-right font-mono text-forest">{row.avg_latency_ms}</td>
                  </tr>
                ))}
                {(!ep.tool_stats || ep.tool_stats.length === 0) && (
                  <tr>
                    <td colSpan={4} className="px-3 py-6 text-center text-forest">
                      No tool metrics recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-card border border-sage-border rounded-lg overflow-hidden">
          <div className="px-4 py-2.5 border-b border-sage-border bg-surface/60 text-xs font-mono uppercase font-semibold text-charcoal">
            Recent ChromaDB Filing Chunks
          </div>
          <div className="divide-y divide-sage-border/60 max-h-72 overflow-y-auto">
            {(lt.recent_chunks || []).slice(0, 8).map((ch) => (
              <div key={ch.id} className="p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-forest mb-1">
                  <span className="px-1.5 py-0.5 rounded bg-sage-soft text-charcoal font-semibold">
                    {ch.metadata?.ticker}
                  </span>
                  <span>{ch.metadata?.doc_type}</span>
                  <span className="ml-auto">{formatUtcShort(ch.metadata?.timestamp_utc)}</span>
                </div>
                <p className="text-charcoal/90 line-clamp-2">{ch.text}</p>
              </div>
            ))}
            {(!lt.recent_chunks || lt.recent_chunks.length === 0) && (
              <div className="p-6 text-center text-xs text-forest">No embedded chunks yet.</div>
            )}
          </div>
        </div>
      </div>

      {/* Recent Conflicts Log */}
      {ep.recent_conflicts?.length > 0 && (
        <div className="bg-card border border-amberalert/40 rounded-lg overflow-hidden">
          <div className="px-4 py-2.5 border-b border-amberalert/30 bg-amberalert/10 flex items-center gap-2 text-xs font-mono uppercase font-semibold text-amberalert">
            <AlertTriangle className="w-3.5 h-3.5" />
            Episodic Conflict Audit Log
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-canvas text-forest font-mono text-[10px] uppercase">
                  <th className="text-left px-3 py-2">Ticker</th>
                  <th className="text-left px-3 py-2">Metric</th>
                  <th className="text-left px-3 py-2">Winner</th>
                  <th className="text-left px-3 py-2">Runner-Up</th>
                  <th className="text-right px-3 py-2">Delta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-sage-border/60">
                {ep.recent_conflicts.slice(0, 8).map((c) => (
                  <tr key={c.id}>
                    <td className="px-3 py-2 font-mono font-semibold">{c.ticker}</td>
                    <td className="px-3 py-2">{c.metric}</td>
                    <td className="px-3 py-2 font-mono text-[11px]">{c.winning_source}</td>
                    <td className="px-3 py-2 font-mono text-[11px] text-forest">{c.runner_up_source}</td>
                    <td className="px-3 py-2 text-right font-mono font-semibold text-amberalert">
                      {Number(c.delta_pct).toFixed(2)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
