"""FastAPI backend with REST + SSE streaming for the Autonomous Financial Research Agent."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from agent.config import get_settings
from agent.orchestrator import FinancialResearchAgent
from agent.schemas import ResearchRequest, TraceEvent
from eval.challenges import CHALLENGES, RESULTS_DIR, get_challenge_presets, run_all_challenges
from eval.evaluator import FinancialAgentEvaluator
from memory.manager import ThreeLayerMemory
from reports.generator import ReportGenerator
from synthesis.engine import SynthesisEngine
from tools.common import set_episodic_cache
from tools.register import build_default_registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("afra.api")

# Shared app components initialized in lifespan
_state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    memory = ThreeLayerMemory(settings)
    set_episodic_cache(memory.episodic)
    registry = build_default_registry(settings)
    synthesis = SynthesisEngine(settings)
    reporter = ReportGenerator()
    evaluator = FinancialAgentEvaluator()
    agent = FinancialResearchAgent(
        registry=registry,
        memory=memory,
        synthesis_engine=synthesis,
        report_generator=reporter,
        evaluator=evaluator,
        settings=settings,
    )
    _state.update(
        {
            "settings": settings,
            "memory": memory,
            "registry": registry,
            "synthesis": synthesis,
            "reporter": reporter,
            "evaluator": evaluator,
            "agent": agent,
        }
    )
    logger.info("AFRA backend ready with %d registered tools (LLM=%s)", len(registry.names()), settings.active_llm_provider())
    yield
    _state.clear()


settings = get_settings()
app = FastAPI(
    title="Project 1A — Autonomous Financial Research Agent API",
    version="1.0.0",
    description="ReAct + Plan-and-Execute financial research agent with 3-layer memory, conflict auditing, and 21-metric evaluator.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _get(key: str) -> Any:
    if key not in _state:
        raise HTTPException(status_code=503, detail="Service initializing")
    return _state[key]


@app.get("/api/health")
async def health() -> dict[str, Any]:
    cfg = _get("settings")
    reg = _get("registry")
    mem = _get("memory")
    return {
        "status": "ok",
        "llm_provider": cfg.active_llm_provider(),
        "tools_registered": len(reg.names()),
        "episodic_runs": mem.episodic.count_runs(),
        "vector_chunks": mem.long_term.count(),
    }


@app.get("/api/tools")
async def list_tools() -> dict[str, Any]:
    reg = _get("registry")
    return {"count": len(reg.names()), "tools": reg.export_llm_schemas()}


@app.get("/api/challenges")
async def list_challenges() -> dict[str, Any]:
    summary_path = RESULTS_DIR / "summary.json"
    latest_summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else None
    return {"presets": get_challenge_presets(), "latest_benchmark": latest_summary}


@app.post("/api/research/run")
async def run_research(request: ResearchRequest) -> dict[str, Any]:
    agent: FinancialResearchAgent = _get("agent")
    result = await agent.run(request)
    return result.model_dump()


@app.post("/api/research/stream")
async def stream_research(request: ResearchRequest) -> StreamingResponse:
    """Stream live Plan -> Think -> Act -> Observe -> Reflect -> Synthesize events via SSE."""
    agent: FinancialResearchAgent = _get("agent")
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def on_trace(ev: TraceEvent) -> None:
        await queue.put({"event": "trace", "data": ev.model_dump()})

    async def runner() -> None:
        try:
            # Apply preset defaults if challenge_id selected and no explicit flags passed
            req = request
            if request.challenge_id:
                preset = next((c for c in CHALLENGES if c["id"] == request.challenge_id), None)
                if preset:
                    p_req: ResearchRequest = preset["request"]
                    req = ResearchRequest(
                        query=request.query or p_req.query,
                        tickers=request.tickers or p_req.tickers,
                        peer_tickers=request.peer_tickers or p_req.peer_tickers,
                        include_transcript_text=request.include_transcript_text or p_req.include_transcript_text,
                        challenge_id=request.challenge_id,
                        simulate_conflict=request.simulate_conflict or p_req.simulate_conflict,
                        simulate_timeout_tools=request.simulate_timeout_tools or p_req.simulate_timeout_tools,
                    )
            result = await agent.run(req, on_trace=on_trace)
            await queue.put({"event": "result", "data": result.model_dump()})
        except Exception as exc:  # noqa: BLE001
            logger.exception("Streaming research run failed")
            await queue.put({"event": "error", "data": {"message": str(exc)}})
        finally:
            await queue.put(None)

    task = asyncio.create_task(runner())

    async def event_gen():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                payload = json.dumps(item["data"], default=str)
                yield f"event: {item['event']}\ndata: {payload}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/runs")
async def list_runs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    mem: ThreeLayerMemory = _get("memory")
    return {"runs": mem.episodic.list_runs(limit=limit)}


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict[str, Any]:
    mem: ThreeLayerMemory = _get("memory")
    row = mem.episodic.get_run(run_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return row


@app.get("/api/runs/{run_id}/export/markdown")
async def export_markdown(run_id: str) -> PlainTextResponse:
    mem: ThreeLayerMemory = _get("memory")
    row = mem.episodic.get_run(run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    return PlainTextResponse(
        content=row["report_markdown"],
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{run_id}_report.md"'},
    )


@app.get("/api/runs/{run_id}/export/html")
async def export_html(run_id: str) -> HTMLResponse:
    mem: ThreeLayerMemory = _get("memory")
    reporter: ReportGenerator = _get("reporter")
    row = mem.episodic.get_run(run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    html_doc = reporter.render_html(row["report_markdown"], title=f"AFRA Report - {run_id}")
    return HTMLResponse(content=html_doc)


@app.get("/api/runs/{run_id}/export/pdf")
async def export_pdf(run_id: str) -> FileResponse:
    mem: ThreeLayerMemory = _get("memory")
    reporter: ReportGenerator = _get("reporter")
    cfg = _get("settings")
    row = mem.episodic.get_run(run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    pdf_path: Path = cfg.exports_path / f"{run_id}_report.pdf"
    reporter.export_pdf(row["report_markdown"], pdf_path, title=f"AFRA Report - {run_id}")
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=f"{run_id}_report.pdf",
    )


@app.get("/api/memory")
async def inspect_memory(
    ticker: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
) -> dict[str, Any]:
    mem: ThreeLayerMemory = _get("memory")
    return mem.inspect(ticker=ticker, session_id=session_id)


@app.get("/api/memory/search")
async def search_vector_memory(
    q: str = Query(..., min_length=2),
    ticker: str | None = Query(default=None),
    top_k: int = Query(default=6, ge=1, le=20),
) -> dict[str, Any]:
    mem: ThreeLayerMemory = _get("memory")
    hits = mem.long_term.query(q, ticker=ticker, top_k=top_k)
    return {"query": q, "ticker": ticker, "hits": hits}


@app.post("/api/eval/run-benchmark")
async def trigger_benchmark() -> dict[str, Any]:
    return await run_all_challenges()


@app.get("/api/eval/summary")
async def get_eval_summary() -> dict[str, Any]:
    summary_path = RESULTS_DIR / "summary.json"
    if not summary_path.exists():
        return {"available": False, "summary": None, "details": []}
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    details = []
    for ch in summary.get("challenges", []):
        res_file = RESULTS_DIR / f"challenge_{int(ch['id']):02d}_result.json"
        if res_file.exists():
            details.append(json.loads(res_file.read_text(encoding="utf-8")))
    return {"available": True, "summary": summary, "details": details}


# ------------------------------------------------------------------------------
# Serve built React frontend (frontend/dist) on single-service deployments
# ------------------------------------------------------------------------------
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend-assets")


@app.get("/", include_in_schema=False)
async def serve_root() -> Any:
    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return FileResponse(str(index_file), media_type="text/html")
    cfg = _get("settings")
    reg = _get("registry")
    return {
        "service": "Project 1A — Autonomous Financial Research Agent (AFRA)",
        "status": "ok",
        "llm_provider": cfg.active_llm_provider(),
        "tools_registered": len(reg.names()),
        "docs": "/docs",
        "health": "/api/health",
        "note": "Frontend build (frontend/dist) not found; run 'cd frontend && npm install && npm run build' during deploy.",
    }


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str) -> Any:
    # Never swallow API/OpenAPI routes
    if full_path.startswith(("api/", "docs", "redoc", "openapi.json")):
        raise HTTPException(status_code=404, detail="Not Found")
    candidate = (FRONTEND_DIST / full_path).resolve()
    try:
        candidate.relative_to(FRONTEND_DIST.resolve())
        if candidate.is_file():
            return FileResponse(str(candidate))
    except ValueError:
        pass
    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return FileResponse(str(index_file), media_type="text/html")
    raise HTTPException(status_code=404, detail="Not Found")
