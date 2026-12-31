"""Unit tests for Module 1 (ToolRegistry, schemas, Orchestrator loop guard & tracing)."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import BaseModel

from agent.orchestrator import FinancialResearchAgent
from agent.schemas import AgentPhase, ResearchRequest, ToolEnvelope
from agent.tool_registry import ToolRegistry


class EchoInput(BaseModel):
    ticker: str


async def _echo_tool(args: EchoInput) -> ToolEnvelope:
    return ToolEnvelope(
        tool_name="market_quote_tool",
        data={"ticker": args.ticker.upper(), "current_price": 150.25, "market_cap": 2_000_000_000_000},
        source="yfinance",
        confidence=0.92,
    )


async def _flaky_tool(args: EchoInput) -> ToolEnvelope:
    raise RuntimeError("transient 503")


async def _slow_tool(args: EchoInput) -> ToolEnvelope:
    await asyncio.sleep(2.0)
    return ToolEnvelope(tool_name="slow_tool", data={"ok": True}, source="slow")


@pytest.mark.asyncio
async def test_registry_validation_and_llm_schema():
    reg = ToolRegistry(default_timeout=2.0, default_retries=0)
    reg.register(
        name="market_quote_tool",
        description="Get quote",
        input_schema=EchoInput,
        handler=_echo_tool,
        authority_rank=3,
    )
    schemas = reg.export_llm_schemas()
    assert len(schemas) == 1
    assert schemas[0]["name"] == "market_quote_tool"
    assert "ticker" in schemas[0]["parameters"]["properties"]

    bad = await reg.execute("market_quote_tool", {})
    assert bad.confidence == 0.0
    assert bad.errors

    good = await reg.execute("market_quote_tool", {"ticker": "aapl"})
    assert good.data["ticker"] == "AAPL"
    assert good.confidence == 0.92


@pytest.mark.asyncio
async def test_registry_timeout_and_retry_logging():
    reg = ToolRegistry(default_timeout=0.1, default_retries=1)
    reg.register(name="flaky", description="fails", input_schema=EchoInput, handler=_flaky_tool)
    reg.register(name="slow", description="times out", input_schema=EchoInput, handler=_slow_tool)

    r1 = await reg.execute("flaky", {"ticker": "MSFT"})
    assert r1.confidence == 0.0
    assert len(r1.errors) == 2

    r2 = await reg.execute("slow", {"ticker": "MSFT"})
    assert r2.confidence == 0.0
    assert any("timed out" in e for e in r2.errors)


@pytest.mark.asyncio
async def test_orchestrator_traces_and_max_iter_guard():
    reg = ToolRegistry(default_timeout=2.0, default_retries=0)
    reg.register(name="market_quote_tool", description="quote", input_schema=EchoInput, handler=_echo_tool)
    agent = FinancialResearchAgent(registry=reg)
    result = await agent.run(ResearchRequest(query="Check AAPL", tickers=["AAPL"], max_iterations=5))

    phases = {e.phase for e in result.trace}
    assert AgentPhase.PLAN in phases
    assert AgentPhase.THINK in phases
    assert AgentPhase.ACT in phases
    assert AgentPhase.OBSERVE in phases
    assert AgentPhase.SYNTHESIZE in phases
    assert AgentPhase.COMPLETE in phases
    assert result.iterations <= 5
    assert result.status == "completed"
