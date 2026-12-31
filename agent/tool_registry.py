"""Dynamic Tool Registry with Pydantic v2 validation, timeouts, backoff, and audit logging."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from agent.schemas import ToolEnvelope, utc_now_iso

logger = logging.getLogger("afra.tool_registry")


ToolHandler = Callable[[BaseModel], Awaitable[ToolEnvelope] | ToolEnvelope]


@dataclass
class ToolSpec:
    """Metadata and execution contract for a registered tool."""

    name: str
    description: str
    input_schema: type[BaseModel]
    handler: ToolHandler
    category: str = "data"
    authority_rank: int = 3  # 1=SEC EDGAR, 2=Transcript, 3=Financial API, 4=News/Web
    timeout_seconds: float = 25.0
    max_retries: int = 2
    tags: list[str] = field(default_factory=list)

    def to_llm_schema(self) -> dict[str, Any]:
        """Expose OpenAI/Gemini-compatible JSON schema for dynamic tool selection."""
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "authority_rank": self.authority_rank,
            "parameters": self.input_schema.model_json_schema(),
        }


class ToolRegistry:
    """Central registry enforcing schema checks, timeouts, retries, and fallbacks."""

    def __init__(self, default_timeout: float = 25.0, default_retries: int = 2) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.default_timeout = default_timeout
        self.default_retries = default_retries
        self._call_history: list[dict[str, Any]] = []

    def register(
        self,
        *,
        name: str,
        description: str,
        input_schema: type[BaseModel],
        handler: ToolHandler,
        category: str = "data",
        authority_rank: int = 3,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        tags: list[str] | None = None,
    ) -> None:
        if name in self._tools:
            logger.warning("Overwriting already registered tool: %s", name)
        self._tools[name] = ToolSpec(
            name=name,
            description=description,
            input_schema=input_schema,
            handler=handler,
            category=category,
            authority_rank=authority_rank,
            timeout_seconds=timeout_seconds if timeout_seconds is not None else self.default_timeout,
            max_retries=max_retries if max_retries is not None else self.default_retries,
            tags=tags or [],
        )

    def has(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' is not registered. Available: {list(self._tools)}")
        return self._tools[name]

    def list_tools(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def export_llm_schemas(self) -> list[dict[str, Any]]:
        """Dynamically export all registered tool schemas for LLM function calling."""
        return [spec.to_llm_schema() for spec in self._tools.values()]

    @property
    def call_history(self) -> list[dict[str, Any]]:
        return list(self._call_history)

    def reset_history(self) -> None:
        self._call_history.clear()

    async def execute(
        self,
        name: str,
        raw_args: dict[str, Any],
        *,
        simulate_timeout: bool = False,
        timeout_override: float | None = None,
    ) -> ToolEnvelope:
        """Validate inputs, run tool with timeout + exponential backoff, always return ToolEnvelope."""
        start = time.perf_counter()
        if name not in self._tools:
            return ToolEnvelope(
                tool_name=name,
                data={},
                source="registry_error",
                confidence=0.0,
                latency_ms=0.0,
                errors=[f"Unknown tool: {name}"],
            )

        spec = self._tools[name]
        try:
            validated_args = spec.input_schema.model_validate(raw_args)
        except ValidationError as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            env = ToolEnvelope(
                tool_name=name,
                data={},
                source="validation_error",
                confidence=0.0,
                latency_ms=latency_ms,
                errors=[f"Input validation failed: {exc}"],
            )
            self._record_call(name, raw_args, env)
            return env

        timeout_s = timeout_override if timeout_override is not None else spec.timeout_seconds
        errors: list[str] = []

        if simulate_timeout:
            errors.append(f"Simulated timeout after {timeout_s:.1f}s for resilience testing")
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            env = ToolEnvelope(
                tool_name=name,
                data={},
                source=f"{name}_timeout_simulation",
                confidence=0.0,
                fallback_used=False,
                latency_ms=latency_ms,
                errors=errors,
            )
            self._record_call(name, raw_args, env)
            return env

        attempts = max(1, spec.max_retries + 1)
        for attempt in range(attempts):
            try:
                result = spec.handler(validated_args)
                if inspect.isawaitable(result):
                    envelope = await asyncio.wait_for(result, timeout=timeout_s)
                else:
                    envelope = result

                if not isinstance(envelope, ToolEnvelope):
                    envelope = ToolEnvelope(
                        tool_name=name,
                        data=envelope if isinstance(envelope, dict) else {"value": envelope},
                        source=name,
                        timestamp_utc=utc_now_iso(),
                    )
                envelope.latency_ms = round((time.perf_counter() - start) * 1000, 2)
                if errors:
                    envelope.errors = errors + envelope.errors
                self._record_call(name, raw_args, envelope)
                return envelope
            except asyncio.TimeoutError:
                msg = f"Attempt {attempt + 1}/{attempts} timed out after {timeout_s}s"
                logger.warning("Tool %s: %s", name, msg)
                errors.append(msg)
            except Exception as exc:  # noqa: BLE001
                msg = f"Attempt {attempt + 1}/{attempts} failed: {type(exc).__name__}: {exc}"
                logger.warning("Tool %s: %s", name, msg)
                errors.append(msg)

            if attempt < attempts - 1:
                await asyncio.sleep(min(2.0, 0.35 * (2**attempt)))

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        env = ToolEnvelope(
            tool_name=name,
            data={},
            source=f"{name}_failed",
            confidence=0.0,
            latency_ms=latency_ms,
            errors=errors,
        )
        self._record_call(name, raw_args, env)
        return env

    def _record_call(self, name: str, args: dict[str, Any], envelope: ToolEnvelope) -> None:
        self._call_history.append(
            {
                "tool_name": name,
                "args": args,
                "source": envelope.source,
                "success": bool(envelope.data) and envelope.confidence > 0,
                "fallback_used": envelope.fallback_used,
                "latency_ms": envelope.latency_ms,
                "errors": envelope.errors,
                "timestamp_utc": envelope.timestamp_utc,
            }
        )
