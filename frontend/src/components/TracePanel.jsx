import React from 'react'
import {
  Activity,
  Brain,
  CheckCircle2,
  Compass,
  Eye,
  GitBranch,
  Play,
  RefreshCw,
  AlertTriangle,
} from 'lucide-react'
import { formatUtcShort } from '../lib/format'

const PHASE_META = {
  PLAN: { label: 'PLAN', icon: Compass, cls: 'bg-sage text-[#F7F9F6]' },
  THINK: { label: 'THINK', icon: Brain, cls: 'bg-sage-soft text-charcoal border border-sage-border' },
  ACT: { label: 'ACT', icon: Play, cls: 'bg-charcoal text-[#F4F6F3]' },
  OBSERVE: { label: 'OBSERVE', icon: Eye, cls: 'bg-card text-charcoal border border-sage' },
  REFLECT: { label: 'REFLECT', icon: RefreshCw, cls: 'bg-amberalert/15 text-amberalert border border-amberalert/40' },
  SYNTHESIZE: { label: 'SYNTHESIZE', icon: GitBranch, cls: 'bg-sage/20 text-charcoal border border-sage' },
  COMPLETE: { label: 'COMPLETE', icon: CheckCircle2, cls: 'bg-sage-dark text-[#F7F9F6]' },
  ERROR: { label: 'ERROR', icon: AlertTriangle, cls: 'bg-amberalert text-white' },
}

export default function TracePanel({ trace = [], isRunning = false, plan = [] }) {
  return (
    <div className="space-y-4">
      {plan.length > 0 && (
        <div className="bg-card border border-sage-border rounded-lg p-4">
          <div className="flex items-center justify-between gap-2 mb-3">
            <h3 className="text-xs font-mono uppercase tracking-wider text-forest font-semibold">
              Execution Plan ({plan.length} Steps)
            </h3>
            <span className="text-[11px] font-mono text-forest/80">
              {plan.filter((p) => p.status === 'done').length} completed
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {plan.map((step) => (
              <div
                key={step.step_id}
                className="flex items-start gap-2.5 px-3 py-2 rounded border border-sage-border/80 bg-canvas/55 text-xs"
              >
                <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-sage-soft text-charcoal shrink-0">
                  {String(step.step_id).padStart(2, '0')}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-charcoal truncate">{step.objective}</div>
                  <div className="font-mono text-[10px] text-forest/80 mt-0.5 truncate">
                    {step.tool_name} · {step.status}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="bg-card border border-sage-border rounded-lg overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-sage-border bg-surface/60">
          <div className="flex items-center gap-2">
            <Activity className={`w-4 h-4 text-sage-dark ${isRunning ? 'animate-pulse' : ''}`} />
            <h3 className="text-xs font-mono uppercase tracking-wider font-semibold text-charcoal">
              Live ReAct Reasoning Trace
            </h3>
          </div>
          <span className="text-[11px] font-mono text-forest">
            {isRunning ? 'STREAMING SSE…' : `${trace.length} events`}
          </span>
        </div>

        {trace.length === 0 ? (
          <div className="p-8 text-center text-sm text-forest">
            Launch a query or select one of the 8 benchmark challenges to stream real-time{' '}
            <span className="font-mono text-xs">PLAN → THINK → ACT → OBSERVE → REFLECT → SYNTHESIZE</span>{' '}
            events.
          </div>
        ) : (
          <div className="divide-y divide-sage-border/60 max-h-[560px] overflow-y-auto">
            {trace.map((ev, idx) => {
              const meta = PHASE_META[ev.phase] || PHASE_META.THINK
              const Icon = meta.icon
              return (
                <div key={`${ev.seq}-${idx}`} className="px-4 py-3 hover:bg-canvas/50 transition-colors">
                  <div className="flex flex-wrap items-center gap-2 mb-1">
                    <span className="font-mono text-[10px] text-forest/75 w-6">
                      #{String(ev.seq ?? idx + 1).padStart(2, '0')}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-mono font-semibold ${meta.cls}`}
                    >
                      <Icon className="w-3 h-3" />
                      {meta.label}
                    </span>
                    {ev.tool_name && (
                      <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-canvas border border-sage-border text-charcoal">
                        {ev.tool_name}
                      </span>
                    )}
                    {typeof ev.latency_ms === 'number' && ev.latency_ms > 0 && (
                      <span className="font-mono text-[10px] text-forest/80">
                        {ev.latency_ms.toFixed(0)} ms
                      </span>
                    )}
                    <span className="ml-auto font-mono text-[10px] text-forest/70">
                      {formatUtcShort(ev.timestamp_utc)}
                    </span>
                  </div>

                  <p className="text-sm text-charcoal leading-snug pl-0 sm:pl-8">{ev.summary}</p>
                  {ev.thought && (
                    <p className="text-xs text-forest mt-1 pl-0 sm:pl-8 leading-relaxed">{ev.thought}</p>
                  )}
                  {ev.observation_preview && (
                    <pre className="mt-1.5 ml-0 sm:ml-8 text-[11px] font-mono text-charcoal bg-canvas/80 border border-sage-border/70 rounded px-2.5 py-1.5 overflow-x-auto">
                      {JSON.stringify(ev.observation_preview)}
                    </pre>
                  )}
                  {ev.error && (
                    <div className="mt-1.5 ml-0 sm:ml-8 text-xs font-mono text-amberalert bg-amberalert/10 border border-amberalert/30 rounded px-2.5 py-1">
                      {ev.error}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
