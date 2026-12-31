"""Autonomous Financial Research Agent — Core Package."""

from agent.config import Settings, get_settings
from agent.schemas import (
    AgentPhase,
    AgentRunResult,
    CitationRecord,
    ConflictRecord,
    PlanStep,
    ResearchRequest,
    ToolEnvelope,
    TraceEvent,
)
from agent.tool_registry import ToolRegistry, ToolSpec

__all__ = [
    "Settings",
    "get_settings",
    "AgentPhase",
    "AgentRunResult",
    "CitationRecord",
    "ConflictRecord",
    "PlanStep",
    "ResearchRequest",
    "ToolEnvelope",
    "TraceEvent",
    "ToolRegistry",
    "ToolSpec",
]
