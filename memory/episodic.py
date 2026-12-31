"""Layer 3 — Episodic Memory: SQLite persistence for runs, tool telemetry, conflicts, and real API cache."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from agent.schemas import utc_now_iso


class EpisodicMemory:
    """Persistent SQLite database tracking past runs, tool latency, conflicts, and cached real snapshots."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS research_runs (
                    run_id TEXT PRIMARY KEY,
                    query TEXT NOT NULL,
                    tickers_json TEXT NOT NULL,
                    challenge_id INTEGER,
                    planner_mode TEXT,
                    status TEXT,
                    overall_score REAL,
                    total_latency_ms REAL,
                    conflicts_count INTEGER DEFAULT 0,
                    citations_count INTEGER DEFAULT 0,
                    summary_json TEXT,
                    report_markdown TEXT,
                    report_json TEXT,
                    eval_scorecard_json TEXT,
                    started_at_utc TEXT,
                    completed_at_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS tool_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT,
                    tool_name TEXT NOT NULL,
                    ticker TEXT,
                    source TEXT,
                    success INTEGER,
                    fallback_used INTEGER,
                    latency_ms REAL,
                    confidence REAL,
                    error_text TEXT,
                    timestamp_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS conflict_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT,
                    ticker TEXT,
                    metric TEXT,
                    winning_source TEXT,
                    winning_value REAL,
                    runner_up_source TEXT,
                    runner_up_value REAL,
                    delta_pct REAL,
                    severity TEXT,
                    rationale TEXT,
                    timestamp_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS ticker_insights (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL,
                    run_id TEXT,
                    stance TEXT,
                    key_insight TEXT,
                    timestamp_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS api_cache (
                    cache_key TEXT PRIMARY KEY,
                    tool_name TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    source TEXT,
                    source_url TEXT,
                    confidence REAL,
                    data_json TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL
                );
                """
            )

    def save_run(self, result_dict: dict[str, Any]) -> None:
        eval_card = result_dict.get("eval_scorecard") or {}
        synthesis = result_dict.get("synthesis") or {}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO research_runs (
                    run_id, query, tickers_json, challenge_id, planner_mode, status,
                    overall_score, total_latency_ms, conflicts_count, citations_count,
                    summary_json, report_markdown, report_json, eval_scorecard_json,
                    started_at_utc, completed_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result_dict["run_id"],
                    result_dict["query"],
                    json.dumps(result_dict.get("tickers", [])),
                    result_dict.get("challenge_id"),
                    result_dict.get("planner_mode", "deterministic"),
                    result_dict.get("status", "completed"),
                    eval_card.get("overall_score"),
                    result_dict.get("total_latency_ms", 0.0),
                    len(result_dict.get("conflicts", [])),
                    len(result_dict.get("citations", [])),
                    json.dumps(
                        {
                            "thesis_stance": synthesis.get("stance"),
                            "headline": synthesis.get("headline"),
                            "executive_summary": (synthesis.get("executive_summary") or "")[:500],
                        }
                    ),
                    result_dict.get("report_markdown", ""),
                    json.dumps(result_dict.get("report_json", {})),
                    json.dumps(eval_card),
                    result_dict.get("started_at_utc"),
                    result_dict.get("completed_at_utc"),
                ),
            )

            # Save recurring ticker insight
            for ticker in result_dict.get("tickers", []):
                conn.execute(
                    """
                    INSERT INTO ticker_insights (ticker, run_id, stance, key_insight, timestamp_utc)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticker.upper(),
                        result_dict["run_id"],
                        synthesis.get("stance", "Neutral"),
                        (synthesis.get("headline") or result_dict["query"])[:300],
                        result_dict.get("completed_at_utc") or utc_now_iso(),
                    ),
                )

            # Save conflicts
            for c in result_dict.get("conflicts", []):
                conn.execute(
                    """
                    INSERT INTO conflict_logs (
                        run_id, ticker, metric, winning_source, winning_value,
                        runner_up_source, runner_up_value, delta_pct, severity, rationale, timestamp_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        result_dict["run_id"],
                        c.get("ticker", ""),
                        c.get("metric", ""),
                        c.get("winning_source", ""),
                        c.get("winning_value", 0.0),
                        c.get("runner_up_source", ""),
                        c.get("runner_up_value", 0.0),
                        c.get("delta_pct", 0.0),
                        c.get("severity", "warning"),
                        c.get("resolution_rationale", ""),
                        c.get("timestamp_utc") or utc_now_iso(),
                    ),
                )

    def log_tool_metric(
        self,
        *,
        run_id: str,
        tool_name: str,
        ticker: str,
        source: str,
        success: bool,
        fallback_used: bool,
        latency_ms: float,
        confidence: float,
        error_text: str | None = None,
        timestamp_utc: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_metrics (
                    run_id, tool_name, ticker, source, success, fallback_used,
                    latency_ms, confidence, error_text, timestamp_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    tool_name,
                    ticker.upper(),
                    source,
                    1 if success else 0,
                    1 if fallback_used else 0,
                    latency_ms,
                    confidence,
                    error_text,
                    timestamp_utc or utc_now_iso(),
                ),
            )

    def save_cached_response(
        self,
        *,
        tool_name: str,
        ticker: str,
        data: dict[str, Any],
        source: str,
        source_url: str | None,
        timestamp_utc: str,
        confidence: float,
    ) -> None:
        key = f"{tool_name}::{ticker.upper()}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO api_cache (
                    cache_key, tool_name, ticker, source, source_url, confidence, data_json, timestamp_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    tool_name,
                    ticker.upper(),
                    source,
                    source_url,
                    confidence,
                    json.dumps(data, default=str),
                    timestamp_utc,
                ),
            )

    def get_cached_response(self, tool_name: str, ticker: str) -> dict[str, Any] | None:
        key = f"{tool_name}::{ticker.upper()}"
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM api_cache WHERE cache_key = ?", (key,)).fetchone()
            if not row:
                return None
            return {
                "tool_name": row["tool_name"],
                "ticker": row["ticker"],
                "source": row["source"],
                "source_url": row["source_url"],
                "confidence": row["confidence"],
                "data": json.loads(row["data_json"]),
                "timestamp_utc": row["timestamp_utc"],
            }

    def get_ticker_history(self, ticker: str, limit: int = 5) -> list[dict[str, Any]]:
        sym = ticker.upper()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT run_id, query, status, overall_score, total_latency_ms,
                       conflicts_count, summary_json, completed_at_utc
                FROM research_runs
                WHERE tickers_json LIKE ?
                ORDER BY completed_at_utc DESC
                LIMIT ?
                """,
                (f'%"{sym}"%', limit),
            ).fetchall()
        return [
            {
                "run_id": r["run_id"],
                "query": r["query"],
                "status": r["status"],
                "overall_score": r["overall_score"],
                "total_latency_ms": r["total_latency_ms"],
                "conflicts_count": r["conflicts_count"],
                "summary": json.loads(r["summary_json"] or "{}"),
                "completed_at_utc": r["completed_at_utc"],
            }
            for r in rows
        ]

    def list_runs(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT run_id, query, tickers_json, challenge_id, planner_mode, status,
                       overall_score, total_latency_ms, conflicts_count, citations_count,
                       summary_json, started_at_utc, completed_at_utc
                FROM research_runs
                ORDER BY completed_at_utc DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "run_id": r["run_id"],
                "query": r["query"],
                "tickers": json.loads(r["tickers_json"] or "[]"),
                "challenge_id": r["challenge_id"],
                "planner_mode": r["planner_mode"],
                "status": r["status"],
                "overall_score": r["overall_score"],
                "total_latency_ms": r["total_latency_ms"],
                "conflicts_count": r["conflicts_count"],
                "citations_count": r["citations_count"],
                "summary": json.loads(r["summary_json"] or "{}"),
                "started_at_utc": r["started_at_utc"],
                "completed_at_utc": r["completed_at_utc"],
            }
            for r in rows
        ]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM research_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                return None
            return {
                "run_id": row["run_id"],
                "query": row["query"],
                "tickers": json.loads(row["tickers_json"] or "[]"),
                "challenge_id": row["challenge_id"],
                "planner_mode": row["planner_mode"],
                "status": row["status"],
                "overall_score": row["overall_score"],
                "total_latency_ms": row["total_latency_ms"],
                "conflicts_count": row["conflicts_count"],
                "citations_count": row["citations_count"],
                "summary": json.loads(row["summary_json"] or "{}"),
                "report_markdown": row["report_markdown"] or "",
                "report_json": json.loads(row["report_json"] or "{}"),
                "eval_scorecard": json.loads(row["eval_scorecard_json"] or "{}"),
                "started_at_utc": row["started_at_utc"],
                "completed_at_utc": row["completed_at_utc"],
            }

    def get_tool_stats(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT tool_name,
                       COUNT(*) AS calls,
                       ROUND(AVG(success) * 100, 1) AS success_rate_pct,
                       ROUND(AVG(fallback_used) * 100, 1) AS fallback_rate_pct,
                       ROUND(AVG(latency_ms), 1) AS avg_latency_ms
                FROM tool_metrics
                GROUP BY tool_name
                ORDER BY calls DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def get_recent_conflicts(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM conflict_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def count_runs(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM research_runs").fetchone()
            return int(row["c"]) if row else 0
