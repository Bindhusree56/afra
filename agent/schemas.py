"""Core Pydantic v2 schemas for the Autonomous Financial Research Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in strict ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class AgentPhase(str, Enum):
    PLAN = "PLAN"
    THINK = "THINK"
    ACT = "ACT"
    OBSERVE = "OBSERVE"
    REFLECT = "REFLECT"
    SYNTHESIZE = "SYNTHESIZE"
    COMPLETE = "COMPLETE"
    ERROR = "ERROR"


class ToolEnvelope(BaseModel):
    """Standardized return envelope required from every financial tool."""

    tool_name: str
    data: dict[str, Any] = Field(default_factory=dict)
    source: str
    source_url: str | None = None
    timestamp_utc: str = Field(default_factory=utc_now_iso)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    fallback_used: bool = False
    fallback_reason: str | None = None
    latency_ms: float = 0.0
    errors: list[str] = Field(default_factory=list)


class PlanStep(BaseModel):
    """A concrete step generated during the PLAN phase."""

    step_id: int
    objective: str
    tool_name: str
    tool_args: dict[str, Any] = Field(default_factory=dict)
    rationale: str
    status: Literal["pending", "in_progress", "done", "skipped", "failed"] = "pending"
    retries: int = 0


class TraceEvent(BaseModel):
    """Structured JSON trace emitted at every reasoning step for SSE & auditability."""

    run_id: str
    seq: int
    phase: AgentPhase
    timestamp_utc: str = Field(default_factory=utc_now_iso)
    summary: str
    thought: str | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None
    observation_preview: dict[str, Any] | None = None
    confidence: float | None = None
    latency_ms: float | None = None
    error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConflictRecord(BaseModel):
    """Deterministic cross-source discrepancy record."""

    metric: str
    ticker: str
    winning_source: str
    winning_value: float
    runner_up_source: str
    runner_up_value: float
    delta_abs: float
    delta_pct: float
    threshold_pct: float = 2.0
    severity: Literal["info", "warning", "high"] = "warning"
    resolution_rationale: str
    timestamp_utc: str = Field(default_factory=utc_now_iso)


class CitationRecord(BaseModel):
    """Auditable source citation entry."""

    citation_id: str
    tag: str
    source_name: str
    url: str | None = None
    filing_date: str | None = None
    timestamp_utc: str
    ticker: str | None = None
    tool_name: str | None = None
    confidence: float = 0.85


class ResearchRequest(BaseModel):
    """User or benchmark request entering the orchestrator."""

    query: str
    tickers: list[str] = Field(default_factory=list)
    challenge_id: int | None = None
    include_transcript_text: str | None = None
    peer_tickers: list[str] = Field(default_factory=list)
    max_iterations: int | None = None
    simulate_conflict: bool = False
    simulate_timeout_tools: list[str] = Field(default_factory=list)
    as_of_utc: str | None = None


class AgentRunResult(BaseModel):
    """Complete result returned by a single autonomous research run."""

    run_id: str
    query: str
    tickers: list[str]
    challenge_id: int | None = None
    planner_mode: Literal["gemini", "openai", "anthropic", "deterministic"]
    started_at_utc: str
    completed_at_utc: str
    total_latency_ms: float
    iterations: int
    plan: list[PlanStep] = Field(default_factory=list)
    trace: list[TraceEvent] = Field(default_factory=list)
    tool_results: list[ToolEnvelope] = Field(default_factory=list)
    conflicts: list[ConflictRecord] = Field(default_factory=list)
    citations: list[CitationRecord] = Field(default_factory=list)
    synthesis: dict[str, Any] = Field(default_factory=dict)
    report_markdown: str = ""
    report_json: dict[str, Any] = Field(default_factory=dict)
    memory_stats: dict[str, Any] = Field(default_factory=dict)
    eval_scorecard: dict[str, Any] = Field(default_factory=dict)
    status: Literal["completed", "partial", "failed"] = "completed"
