"""Layer 1 — Short-Term Memory: session scratchpad + token-budgeted sliding context window."""

from __future__ import annotations

import json
from typing import Any

from agent.schemas import utc_now_iso


def _estimate_tokens(obj: Any) -> int:
    text = obj if isinstance(obj, str) else json.dumps(obj, default=str)
    return max(1, len(text) // 4)


class ShortTermMemory:
    """In-session working memory with a Redis-compatible key/value interface and compaction."""

    def __init__(self, token_budget: int = 12000) -> None:
        self.token_budget = token_budget
        self._sessions: dict[str, dict[str, Any]] = {}

    def start_session(self, session_id: str, query: str, tickers: list[str]) -> None:
        self._sessions[session_id] = {
            "session_id": session_id,
            "query": query,
            "tickers": tickers,
            "created_at_utc": utc_now_iso(),
            "kv": {},
            "observations": [],
            "traces": [],
            "compacted_summaries": [],
        }

    def _ensure(self, session_id: str) -> dict[str, Any]:
        if session_id not in self._sessions:
            self.start_session(session_id, "", [])
        return self._sessions[session_id]

    def set(self, session_id: str, key: str, value: Any) -> None:
        sess = self._ensure(session_id)
        sess["kv"][key] = {"value": value, "updated_at_utc": utc_now_iso()}

    def get(self, session_id: str, key: str, default: Any = None) -> Any:
        sess = self._sessions.get(session_id)
        if not sess or key not in sess["kv"]:
            return default
        return sess["kv"][key]["value"]

    def add_observation(
        self,
        session_id: str,
        *,
        tool_name: str,
        source: str,
        summary: str,
        payload: dict[str, Any],
        timestamp_utc: str | None = None,
    ) -> None:
        sess = self._ensure(session_id)
        entry = {
            "tool_name": tool_name,
            "source": source,
            "summary": summary,
            "tokens": _estimate_tokens(payload),
            "timestamp_utc": timestamp_utc or utc_now_iso(),
            "payload_keys": list(payload.keys())[:12],
        }
        sess["observations"].append(entry)
        self._compact_if_needed(sess)

    def add_trace(self, session_id: str, trace_event: dict[str, Any]) -> None:
        sess = self._ensure(session_id)
        sess["traces"].append(trace_event)

    def _compact_if_needed(self, sess: dict[str, Any]) -> None:
        total_tokens = sum(o.get("tokens", 0) for o in sess["observations"])
        while total_tokens > self.token_budget and len(sess["observations"]) > 4:
            oldest = sess["observations"].pop(0)
            sess["compacted_summaries"].append(
                f"[{oldest['timestamp_utc']}] {oldest['tool_name']} ({oldest['source']}): "
                f"{oldest['summary']} [keys={','.join(oldest['payload_keys'][:5])}]"
            )
            total_tokens = sum(o.get("tokens", 0) for o in sess["observations"])

    def get_context_window(self, session_id: str) -> dict[str, Any]:
        sess = self._sessions.get(session_id)
        if not sess:
            return {"observations": [], "compacted_summaries": [], "estimated_tokens": 0}
        est = sum(o.get("tokens", 0) for o in sess["observations"])
        return {
            "session_id": session_id,
            "query": sess["query"],
            "tickers": sess["tickers"],
            "compacted_summaries": sess["compacted_summaries"],
            "observations": sess["observations"],
            "estimated_tokens": est,
            "token_budget": self.token_budget,
        }

    def snapshot(self, session_id: str | None = None) -> dict[str, Any]:
        """Inspect latest session (or requested session) for the Memory Inspector UI."""
        if not self._sessions:
            return {"sessions_count": 0, "active_session": None, "observations": [], "scratchpad": {}}
        target_id = session_id if session_id in self._sessions else list(self._sessions.keys())[-1]
        sess = self._sessions[target_id]
        est_tokens = sum(o.get("tokens", 0) for o in sess["observations"])
        return {
            "sessions_count": len(self._sessions),
            "active_session": target_id,
            "query": sess["query"],
            "tickers": sess["tickers"],
            "created_at_utc": sess["created_at_utc"],
            "estimated_tokens": est_tokens,
            "token_budget": self.token_budget,
            "compacted_count": len(sess["compacted_summaries"]),
            "compacted_summaries": sess["compacted_summaries"][-10:],
            "observations": sess["observations"][-20:],
            "scratchpad_keys": list(sess["kv"].keys()),
            "trace_count": len(sess["traces"]),
        }
