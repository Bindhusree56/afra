# Project 1A — Autonomous Financial Research Agent (AFRA)

A production-grade, fully autonomous AI financial research agent replicating a junior equity analyst's workflow: real multi-source data collection, three-layer persistent memory, deterministic conflict resolution, institutional report export (Markdown / JSON / HTML / PDF), 21-metric evaluation, 8-challenge benchmark suite, and a clean duochromatic React frontend.

## Architecture Diagram

```mermaid
flowchart LR
    U["User / Benchmark Preset"] --> API["FastAPI Backend + SSE Stream"]
    API --> ORCH["ReAct + Plan-and-Execute Orchestrator"]
    ORCH --> REG["Dynamic Tool Registry (11 Real Tools)"]
    REG --> SEC["SEC EDGAR (data.sec.gov)"]
    REG --> YF["yfinance (Quotes / Financials / Tech / Macro / Peers)"]
    REG --> NEWS["Google News RSS / Finnhub / NewsAPI"]
    REG --> WEB["DuckDuckGo / Tavily Search"]
    ORCH --> MEM["Three-Layer Memory"]
    MEM --> ST["L1: Short-Term Scratchpad"]
    MEM --> LT["L2: ChromaDB Vector Store"]
    MEM --> EP["L3: SQLite Episodic & Cache"]
    ORCH --> SYN["Synthesis & Conflict Engine (>2% Delta)"]
    SYN --> REP["Report Generator (MD / JSON / HTML / PDF)"]
    REP --> EVAL["21-Metric Evaluator (5 Pillars)"]
    EVAL --> UI["React + Vite + Tailwind (Pale Sage Ivory UI)"]
```

## Key Features & ZT Rubric Alignment

- **Zero Mock Data:** All 11 tools call live public endpoints (`data.sec.gov`, `yfinance`, Google News RSS, DuckDuckGo) with exponential backoff and SQLite real-snapshot fallback chains.
- **UTC Timestamp Hygiene:** Every timestamp (SEC filing dates, RSS RFC-2822 dates, market epochs) is normalized to ISO-8601 UTC (`...Z`).
- **Deterministic Conflict Resolution:** Metrics disagreeing by `>2.0%` across sources are flagged, resolved using the Source Authority Hierarchy (`SEC EDGAR > Official Earnings Transcript > Financial API > News/Web`), and logged in Section 7 of every report.
- **Auditable Inline Citations:** Quantitative claims carry source tags (e.g., `[SEC 10-K FY2025]`, `[yfinance]`, `[Google News RSS]`) mapped to URLs and UTC timestamps in Section 8.
- **Duochromatic UI Palette:** `#E5E8E2` (Pale Sage Ivory canvas), `#789575` (Muted Forest Sage accent), `#303B3B` (Deep Charcoal text), and `#C8792C` (Burnt Amber conflict/alert highlight only).

## Registered Tools (11)

1. `sec_edgar_search` — CIK lookup + recent 10-K / 10-Q / 8-K filings (`data.sec.gov`)
2. `sec_filing_extractor` — Audited XBRL metrics + Item 1A (Risks) / Item 7 (MD&A) excerpts
3. `market_quote_tool` — Live price, market cap, 52W range, beta, analyst targets (`yfinance`)
4. `financial_statements_tool` — Annual income statement, balance sheet, cash flow
5. `valuation_ratios_tool` — P/E, Forward P/E, EV/EBITDA, P/B, ROE, margins, D/E, FCF yield
6. `earnings_transcript_tool` — Uploaded transcript parser or live earnings commentary search
7. `financial_news_tool` — UTC-timestamped news & sentiment (`Finnhub` / `NewsAPI` / Google News RSS)
8. `web_search_tool` — Macro/catalyst search (`Tavily` / DuckDuckGo / RSS fallback)
9. `peer_comparison_tool` — Target vs. 2–3 industry peers matrix + medians
10. `technical_summary_tool` — SMA 50/200, RSI-14, annualized volatility, drawdown, chart series
11. `macro_context_tool` — S&P 500, NASDAQ, VIX, US 10Y yield, matched sector ETF comparison

## Quick Start

### 1. Environment Configuration
```bash
cp .env.example .env
# Optionally set GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY / SEC_USER_AGENT
# Without LLM keys, the agent cleanly uses its deterministic analyst planner/synthesizer.
```

### 2. Backend Setup (Python 3.11+)
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run unit tests
pytest -v

# Start FastAPI server (http://localhost:8000)
uvicorn api.main:app --reload --port 8000
```

### 3. Frontend Setup (React + Vite + Tailwind)
```bash
cd frontend
npm install
npm run dev
# Opens on http://localhost:5173 (proxies /api -> http://127.0.0.1:8000)
```

### 4. Run the 8-Challenge Benchmark Suite
```bash
python -m eval.challenges
# Outputs JSON + Markdown reports & scorecards to eval/results/
```

### 5. Docker Compose
```bash
docker compose up --build
```

## Project Structure

```text
afra/
├── agent/          # Config, Pydantic schemas, LLM client, ToolRegistry, ReAct orchestrator
├── tools/          # 11 real data collection tools + shared UTC/backoff/cache helpers
├── memory/         # L1 Short-Term, L2 ChromaDB Vector Store, L3 SQLite Episodic Store
├── synthesis/      # Multi-source verification & >2% conflict resolution engine
├── reports/        # Markdown, JSON, themed HTML, and ReportLab PDF exporter
├── eval/           # 21-metric evaluator, 8 progressive challenges, and eval/results/
├── api/            # FastAPI server with REST + SSE live trace streaming
├── tests/          # Automated pytest unit suite
├── frontend/       # React + Vite + Tailwind + Recharts duochromatic UI
├── ARCHITECTURE_DECISIONS.md
├── Dockerfile
└── docker-compose.yml
```

## 8-Challenge Benchmark Results

Executed live against SEC EDGAR (`data.sec.gov`), `yfinance`, Google News RSS, and DuckDuckGo (`eval/results/SUMMARY.md`):

- **Average Score:** **98.19 / 100** (`8/8` passed)
- **Memory Hit Verification:** Challenges 6–8 automatically hit persistent ChromaDB/SQLite cache (`mem_hit: YES`), reducing runtime from `18.6s` to `2.4s–5.7s`.
- **Conflict Audit Verification:** Challenge 6 flagged both injected mismatches (`8.50%` Revenue, `11.02%` EPS) and real SEC-vs-`yfinance` debt differences (`38.52%`, `17.45%`).
- **Fallback Verification:** Challenge 7 recovered cleanly from simulated timeouts on `market_quote_tool` and `financial_news_tool` using real cached SQLite snapshots.

## Module Checklist

- [x] Module 1: Agent Core & Tool Registry (`agent/`)
- [x] Module 2: 11 Real Data Collection Tools (`tools/`)
- [x] Module 3: Three-Layer Memory System (`memory/`)
- [x] Module 4: Multi-Source Synthesis & Conflict Resolution (`synthesis/`)
- [x] Module 5: Investment Research Report Generator (`reports/`)
- [x] Module 6: 21-Metric Evaluation Framework (`eval/evaluator.py`)
- [x] Module 7: 8 Progressive Research Challenges (`eval/challenges.py`, `eval/results/`)
- [x] Module 8: Duochromatic Web Frontend, Docker Hygiene & Docs (`frontend/`, `README.md`, `ARCHITECTURE_DECISIONS.md`)

## Security & Repo Hygiene
- `.env` and runtime databases (`data/`) are strictly excluded via `.gitignore`.
- All API keys are loaded solely from environment variables via `pydantic-settings`.
- Informational research output only — not financial advice.
