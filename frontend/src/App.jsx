import React, { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  Award,
  Database,
  FileText,
  History,
  Play,
  Sparkles,
  Wrench,
} from 'lucide-react'
import TracePanel from './components/TracePanel'
import MemoryInspector from './components/MemoryInspector'
import ReportViewer from './components/ReportViewer'
import EvalScorecard from './components/EvalScorecard'

const TABS = [
  { id: 'trace', label: 'Live Trace', icon: Activity },
  { id: 'report', label: 'Report & Conflicts', icon: FileText },
  { id: 'memory', label: 'Memory Inspector', icon: Database },
  { id: 'eval', label: 'Eval Scorecard', icon: Award },
]

export default function App() {
  const [activeTab, setActiveTab] = useState('trace')
  const [query, setQuery] = useState('Provide a comprehensive fundamental and risk-adjusted investment report for AAPL.')
  const [tickerInput, setTickerInput] = useState('AAPL')
  const [selectedChallenge, setSelectedChallenge] = useState(null)

  const [health, setHealth] = useState(null)
  const [presets, setPresets] = useState([])
  const [runs, setRuns] = useState([])
  const [memoryData, setMemoryData] = useState(null)
  const [benchmarkSummary, setBenchmarkSummary] = useState(null)

  const [isRunning, setIsRunning] = useState(false)
  const [runningBenchmark, setRunningBenchmark] = useState(false)
  const [trace, setTrace] = useState([])
  const [plan, setPlan] = useState([])
  const [currentRun, setCurrentRun] = useState(null)
  const [errorMsg, setErrorMsg] = useState('')

  const loadBootstrap = useCallback(async () => {
    try {
      const [hRes, cRes, rRes, eRes, mRes] = await Promise.all([
        fetch('/api/health'),
        fetch('/api/challenges'),
        fetch('/api/runs?limit=12'),
        fetch('/api/eval/summary'),
        fetch('/api/memory'),
      ])
      if (hRes.ok) setHealth(await hRes.json())
      if (cRes.ok) {
        const cJson = await cRes.json()
        setPresets(cJson.presets || [])
        if (cJson.latest_benchmark) setBenchmarkSummary(cJson.latest_benchmark)
      }
      if (rRes.ok) {
        const rJson = await rRes.json()
        setRuns(rJson.runs || [])
      }
      if (eRes.ok) {
        const eJson = await eRes.json()
        if (eJson.summary) setBenchmarkSummary(eJson.summary)
      }
      if (mRes.ok) setMemoryData(await mRes.json())
    } catch {
      // Backend might not be started yet during static preview
    }
  }, [])

  useEffect(() => {
    loadBootstrap()
  }, [loadBootstrap])

  const refreshMemory = useCallback(async () => {
    const res = await fetch('/api/memory')
    if (res.ok) setMemoryData(await res.json())
  }, [])

  const searchVectorMemory = useCallback(async (q) => {
    const res = await fetch(`/api/memory/search?q=${encodeURIComponent(q)}&top_k=6`)
    if (!res.ok) return []
    const data = await res.json()
    return data.hits || []
  }, [])

  const selectPreset = (preset) => {
    setSelectedChallenge(preset.id)
    setQuery(preset.query)
    setTickerInput((preset.tickers || []).join(', '))
  }

  const handleOpenRun = async (runId) => {
    const res = await fetch(`/api/runs/${runId}`)
    if (!res.ok) return
    const data = await res.json()
    setCurrentRun(data)
    setActiveTab('report')
  }

  const handleRunAgent = async (e) => {
    e?.preventDefault()
    if (isRunning || !query.trim()) return

    setIsRunning(true)
    setErrorMsg('')
    setTrace([])
    setPlan([])
    setActiveTab('trace')

    const parsedTickers = tickerInput
      .split(/[,\s]+/)
      .map((t) => t.trim().toUpperCase())
      .filter(Boolean)

    try {
      const response = await fetch('/api/research/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: query.trim(),
          tickers: parsedTickers,
          challenge_id: selectedChallenge,
        }),
      })

      if (!response.ok || !response.body) {
        throw new Error(`Server returned HTTP ${response.status}`)
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const blocks = buffer.split('\n\n')
        buffer = blocks.pop() || ''

        for (const block of blocks) {
          const eventLine = block.split('\n').find((l) => l.startsWith('event:'))
          const dataLine = block.split('\n').find((l) => l.startsWith('data:'))
          if (!dataLine) continue
          const evType = eventLine ? eventLine.slice(6).trim() : 'message'
          const payload = JSON.parse(dataLine.slice(5).trim())

          if (evType === 'trace') {
            setTrace((prev) => [...prev, payload])
            if (payload.phase === 'PLAN' && payload.metadata?.plan_steps) {
              setPlan(payload.metadata.plan_steps)
            }
          } else if (evType === 'result') {
            setCurrentRun(payload)
            if (payload.plan) setPlan(payload.plan)
            if (payload.trace) setTrace(payload.trace)
            setActiveTab('report')
          } else if (evType === 'error') {
            setErrorMsg(payload.message || 'Autonomous run failed.')
          }
        }
      }
      await loadBootstrap()
    } catch (err) {
      setErrorMsg(err.message || 'Failed to connect to AFRA backend API.')
    } finally {
      setIsRunning(false)
    }
  }

  const handleRunBenchmark = async () => {
    setRunningBenchmark(true)
    setErrorMsg('')
    try {
      const res = await fetch('/api/eval/run-benchmark', { method: 'POST' })
      if (!res.ok) throw new Error(`Benchmark failed (HTTP ${res.status})`)
      const summary = await res.json()
      setBenchmarkSummary(summary)
      await loadBootstrap()
    } catch (err) {
      setErrorMsg(err.message || 'Benchmark execution failed.')
    } finally {
      setRunningBenchmark(false)
    }
  }

  return (
    <div className="min-h-screen bg-canvas text-charcoal flex flex-col">
      {/* Header */}
      <header className="border-b border-sage-border bg-card/85 backdrop-blur sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-sage flex items-center justify-center text-[#F7F9F6] shrink-0">
              <Sparkles className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h1 className="text-sm sm:text-base font-semibold tracking-tight text-charcoal truncate">
                AFRA · Autonomous Financial Research Agent
              </h1>
              <p className="text-[11px] font-mono text-forest truncate">
                Project 1A · ReAct + Plan-and-Execute · 3-Layer Memory
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-canvas border border-sage-border text-charcoal">
              <Wrench className="w-3 h-3 text-sage-dark" />
              {health?.tools_registered ?? 11} Tools
            </span>
            <span className="px-2.5 py-1 rounded-full bg-canvas border border-sage-border text-forest">
              Mode: {health?.llm_provider ?? 'connecting…'}
            </span>
            <span className="px-2.5 py-1 rounded-full bg-sage-soft text-charcoal">
              {health?.vector_chunks ?? 0} Chunks · {health?.episodic_runs ?? 0} Runs
            </span>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-6 flex-1 space-y-6">
        {/* Research Query Bar */}
        <section className="bg-card border border-sage-border rounded-xl p-4 sm:p-5 space-y-4">
          <form onSubmit={handleRunAgent} className="grid grid-cols-1 lg:grid-cols-12 gap-3">
            <div className="lg:col-span-2">
              <label className="block text-[10px] font-mono uppercase tracking-wider text-forest mb-1">
                Ticker(s)
              </label>
              <input
                type="text"
                value={tickerInput}
                onChange={(e) => {
                  setTickerInput(e.target.value)
                  setSelectedChallenge(null)
                }}
                placeholder="AAPL, MSFT"
                className="w-full px-3 py-2.5 rounded-lg bg-canvas border border-sage-border font-mono text-sm text-charcoal focus:outline-none focus:border-sage"
              />
            </div>

            <div className="lg:col-span-8">
              <label className="block text-[10px] font-mono uppercase tracking-wider text-forest mb-1">
                Research Objective
              </label>
              <input
                type="text"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value)
                  setSelectedChallenge(null)
                }}
                placeholder="Ask for fundamental valuation, earnings catalysts, peer comparison, or conflict audit…"
                className="w-full px-3.5 py-2.5 rounded-lg bg-canvas border border-sage-border text-sm text-charcoal placeholder:text-forest/60 focus:outline-none focus:border-sage"
              />
            </div>

            <div className="lg:col-span-2 flex items-end">
              <button
                type="submit"
                disabled={isRunning}
                className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-sage hover:bg-sage-dark disabled:opacity-60 text-[#F7F9F6] text-sm font-medium transition-colors"
              >
                <Play className="w-4 h-4" />
                {isRunning ? 'Running…' : 'Run Agent'}
              </button>
            </div>
          </form>

          {/* 8 Challenge Presets */}
          {presets.length > 0 && (
            <div>
              <div className="text-[10px] font-mono uppercase tracking-wider text-forest mb-2">
                Challenge Presets (1–8)
              </div>
              <div className="flex flex-wrap gap-1.5">
                {presets.map((p) => {
                  const active = selectedChallenge === p.id
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => selectPreset(p)}
                      title={p.description}
                      className={`px-2.5 py-1 rounded-md text-[11px] font-mono border transition-colors ${
                        active
                          ? 'bg-sage text-[#F7F9F6] border-sage'
                          : 'bg-canvas border-sage-border text-charcoal hover:bg-sage-soft'
                      }`}
                    >
                      C{p.id}: {(p.tickers || []).join('/')}
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {errorMsg && (
            <div className="text-xs font-mono text-amberalert bg-amberalert/10 border border-amberalert/40 rounded-lg px-3 py-2">
              {errorMsg}
            </div>
          )}
        </section>

        {/* Navigation Tabs */}
        <nav className="flex flex-wrap items-center justify-between gap-3 border-b border-sage-border pb-2">
          <div className="flex flex-wrap gap-1.5">
            {TABS.map((t) => {
              const Icon = t.icon
              const isActive = activeTab === t.id
              return (
                <button
                  key={t.id}
                  onClick={() => setActiveTab(t.id)}
                  className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-medium transition-colors ${
                    isActive
                      ? 'bg-charcoal text-[#F4F6F3]'
                      : 'text-forest hover:bg-sage-soft/70 hover:text-charcoal'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {t.label}
                </button>
              )
            })}
          </div>

          {runs.length > 0 && (
            <div className="flex items-center gap-2 text-xs">
              <History className="w-3.5 h-3.5 text-forest" />
              <select
                onChange={(e) => e.target.value && handleOpenRun(e.target.value)}
                value={currentRun?.run_id || ''}
                className="px-2.5 py-1.5 rounded border border-sage-border bg-card font-mono text-[11px] text-charcoal max-w-[230px]"
              >
                <option value="">Recent runs ({runs.length})</option>
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {(r.tickers || []).join('/')} · {r.overall_score != null ? Number(r.overall_score).toFixed(1) : '—'} pts · {r.run_id.slice(0, 10)}
                  </option>
                ))}
              </select>
            </div>
          )}
        </nav>

        {/* Active View */}
        <section>
          {activeTab === 'trace' && <TracePanel trace={trace} plan={plan} isRunning={isRunning} />}
          {activeTab === 'report' && <ReportViewer run={currentRun} />}
          {activeTab === 'memory' && (
            <MemoryInspector
              memoryData={memoryData}
              onRefresh={refreshMemory}
              onSearchVector={searchVectorMemory}
            />
          )}
          {activeTab === 'eval' && (
            <EvalScorecard
              activeScorecard={currentRun?.eval_scorecard}
              benchmarkSummary={benchmarkSummary}
              onRunBenchmark={handleRunBenchmark}
              runningBenchmark={runningBenchmark}
            />
          )}
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-sage-border bg-card/60 py-3 px-4 sm:px-6 text-center text-[11px] font-mono text-forest">
        AFRA · Zero Mock Data · UTC-Normalized Citations · Source Authority Hierarchy (SEC EDGAR &gt; Transcript &gt; API &gt; News)
      </footer>
    </div>
  )
}
