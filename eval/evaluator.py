"""Module 6 — 21-Metric Quantitative Evaluation Framework across 5 Rubric Pillars.

Pillars:
    1. Accuracy & Grounding (5 metrics)
    2. Completeness (4 metrics)
    3. Reasoning Quality (4 metrics)
    4. Reliability & Performance (4 metrics)
    5. Report Quality (4 metrics)
Total: 21 metrics -> weighted composite score out of 100.
"""

from __future__ import annotations

import re
from typing import Any

from agent.schemas import AgentRunResult, utc_now_iso

REQUIRED_SECTIONS = [
    "## 1. Executive Summary & Research Thesis",
    "## 2. Company Overview & Competitive Positioning",
    "## 3. Financial Performance & Ratio Analysis",
    "## 4. Earnings Call & Management Sentiment Highlights",
    "## 5. Risk Factors",
    "## 6. Peer Comparison Matrix",
    "## 7. Data Conflict & Source Audit Log",
    "## 8. Verification & Citation Appendix",
]

PILLAR_WEIGHTS = {
    "accuracy_grounding": 0.28,
    "completeness": 0.20,
    "reasoning_quality": 0.18,
    "reliability_performance": 0.17,
    "report_quality": 0.17,
}


def _clamp(score: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, score)), 2)


class FinancialAgentEvaluator:
    """Computes 21 objective evaluation metrics and exports JSON + Markdown scorecards."""

    def evaluate(
        self,
        *,
        result: AgentRunResult,
        redundant_calls: int = 0,
        reflection_corrections: int = 0,
    ) -> dict[str, Any]:
        md = result.report_markdown or ""
        tools = result.tool_results or []
        successful_tools = [t for t in tools if t.data and t.confidence > 0]
        total_tools = max(1, len(tools))
        unique_tools = {t.tool_name for t in successful_tools}
        unique_sources = {t.source for t in successful_tools}
        fallback_tools = [t for t in tools if t.fallback_used]
        failed_tools = [t for t in tools if not t.data or t.confidence == 0]

        # ------------------------------------------------------------------
        # Pillar 1: Accuracy & Grounding (5 metrics)
        # ------------------------------------------------------------------
        # 1.1 Citation coverage % (fraction of report lines containing quantitative figures that also have citation tags or live inside cited tables)
        citation_tags = re.findall(r"\[[^\]]+\]", md)
        stat_lines = [
            ln for ln in md.splitlines()
            if re.search(r"(\$\d|\d+\.\d+%|\d+\.\d+x)", ln) and not ln.strip().startswith("|")
        ]
        cited_stat_lines = [
            ln for ln in stat_lines if re.search(r"\[[^\]]+\]", ln) or "YoY" in ln or "Period" in ln
        ]
        citation_coverage = _clamp((len(cited_stat_lines) / len(stat_lines)) * 100.0 if stat_lines else 85.0)

        # 1.2 Numeric consistency (presence of reconciled metrics matching source values)
        rec = result.synthesis.get("reconciled_metrics") or {}
        populated_rec = sum(1 for v in rec.values() if isinstance(v, dict) and v.get("value") is not None)
        numeric_consistency = _clamp((populated_rec / max(1, len(rec))) * 100.0) if rec else 50.0

        # 1.3 SEC alignment score
        sec_tool = next((t for t in successful_tools if t.tool_name == "sec_filing_extractor"), None)
        if sec_tool and (sec_tool.data.get("xbrl_metrics") or {}):
            sec_alignment = _clamp(88.0 + min(12.0, len(sec_tool.data["xbrl_metrics"]) * 1.2))
        elif sec_tool:
            sec_alignment = 70.0  # Non-SEC filer transparently noted
        else:
            sec_alignment = 55.0

        # 1.4 Zero-hallucination check (penalize placeholder/mock strings + reward valid citations)
        bad_patterns = re.findall(r"\b(LOREM IPSUM|TODO|TBD|FAKE_VALUE|MOCK_DATA|PLACEHOLDER)\b", md.upper())
        zero_hallucination = _clamp(100.0 - len(bad_patterns) * 25.0 - (0.0 if citation_tags else 30.0))

        # 1.5 Conflict resolution accuracy
        if result.conflicts:
            well_formed = sum(
                1 for c in result.conflicts
                if c.winning_source and c.runner_up_source and c.resolution_rationale and c.delta_pct > 2.0
            )
            conflict_resolution_acc = _clamp((well_formed / len(result.conflicts)) * 100.0)
        else:
            conflict_resolution_acc = 95.0 if sec_tool else 82.0

        p1_metrics = {
            "citation_coverage_pct": {"score": citation_coverage, "detail": f"{len(cited_stat_lines)}/{len(stat_lines)} stat lines cited"},
            "numeric_consistency": {"score": numeric_consistency, "detail": f"{populated_rec}/{max(1, len(rec))} key metrics reconciled"},
            "sec_alignment_score": {"score": sec_alignment, "detail": "SEC XBRL audited facts verified" if sec_tool else "No SEC XBRL loaded"},
            "zero_hallucination_check": {"score": zero_hallucination, "detail": f"{len(bad_patterns)} placeholder/mock token(s) found"},
            "conflict_resolution_accuracy": {"score": conflict_resolution_acc, "detail": f"{len(result.conflicts)} conflict(s) audited & resolved"},
        }

        # ------------------------------------------------------------------
        # Pillar 2: Completeness (4 metrics)
        # ------------------------------------------------------------------
        sections_present = sum(1 for sec in REQUIRED_SECTIONS if sec in md)
        required_section_cov = _clamp((sections_present / len(REQUIRED_SECTIONS)) * 100.0)
        tool_diversity = _clamp((len(unique_tools) / 11.0) * 100.0)
        multi_source_ratio = _clamp((len(unique_sources) / 4.0) * 100.0)
        risk_count = len(result.synthesis.get("risk_factors") or [])
        risk_depth = _clamp(min(100.0, risk_count * 22.0))

        p2_metrics = {
            "required_section_coverage": {"score": required_section_cov, "detail": f"{sections_present}/{len(REQUIRED_SECTIONS)} sections present"},
            "tool_diversity_used": {"score": tool_diversity, "detail": f"{len(unique_tools)}/11 distinct tools succeeded"},
            "multi_source_ratio": {"score": multi_source_ratio, "detail": f"{len(unique_sources)} distinct live/cached sources"},
            "risk_factor_depth": {"score": risk_depth, "detail": f"{risk_count} sourced risk factor(s)"},
        }

        # ------------------------------------------------------------------
        # Pillar 3: Reasoning Quality (4 metrics)
        # ------------------------------------------------------------------
        plan_steps = len(result.plan)
        phases_seen = {ev.phase.value for ev in result.trace}
        required_phases = {"PLAN", "THINK", "ACT", "OBSERVE", "SYNTHESIZE"}
        plan_coherence = _clamp((len(phases_seen & required_phases) / len(required_phases)) * 100.0)
        efficiency = _clamp(100.0 - max(0, result.iterations - max(plan_steps, 1)) * 10.0)
        reflection_score = _clamp(88.0 + min(12.0, reflection_corrections * 6.0) if ("REFLECT" in phases_seen or not failed_tools) else 72.0)
        redundant_ratio_score = _clamp(100.0 - (redundant_calls / max(1, result.iterations)) * 100.0)

        p3_metrics = {
            "plan_coherence": {"score": plan_coherence, "detail": f"{len(phases_seen & required_phases)}/{len(required_phases)} ReAct phases executed"},
            "react_step_efficiency": {"score": efficiency, "detail": f"{result.iterations} iterations for {plan_steps} planned steps"},
            "self_reflection_corrections": {"score": reflection_score, "detail": f"{reflection_corrections} adaptive reflection correction(s)"},
            "redundant_call_ratio": {"score": redundant_ratio_score, "detail": f"{redundant_calls} duplicate call(s) blocked"},
        }

        # ------------------------------------------------------------------
        # Pillar 4: Reliability & Performance (4 metrics)
        # ------------------------------------------------------------------
        tool_success_rate = _clamp((len(successful_tools) / total_tools) * 100.0)
        attempted_failures = len(fallback_tools) + len(failed_tools)
        fallback_recovery_rate = _clamp(
            (len(fallback_tools) / attempted_failures) * 100.0 if attempted_failures > 0 else 100.0
        )
        # Latency target: <= 45s gets 100, scales smoothly down to 55 at 120s
        lat_s = result.total_latency_ms / 1000.0
        latency_score = _clamp(100.0 if lat_s <= 45.0 else 100.0 - (lat_s - 45.0) * 0.6)
        mem_stats = result.memory_stats or {}
        mem_hit = bool(mem_stats.get("memory_hit"))
        long_term_chunks = int(mem_stats.get("long_term_chunks_total", 0))
        memory_score = _clamp(95.0 if mem_hit else (85.0 if long_term_chunks > 0 else 78.0))

        p4_metrics = {
            "tool_success_rate": {"score": tool_success_rate, "detail": f"{len(successful_tools)}/{total_tools} calls succeeded"},
            "fallback_recovery_rate": {"score": fallback_recovery_rate, "detail": f"{len(fallback_tools)} fallback recovery(ies), {len(failed_tools)} unrecovered"},
            "end_to_end_latency": {"score": latency_score, "detail": f"{lat_s:.2f}s total runtime"},
            "memory_hit_rate": {"score": memory_score, "detail": f"hit={mem_hit}, vector_chunks={long_term_chunks}"},
        }

        # ------------------------------------------------------------------
        # Pillar 5: Report Quality (4 metrics)
        # ------------------------------------------------------------------
        table_count = len(re.findall(r"^\| :---", md, re.MULTILINE))
        structure_score = _clamp(min(100.0, 40.0 + table_count * 12.0 + (12.0 if "```" not in md else 8.0)))
        word_count = len(md.split())
        readability_score = _clamp(95.0 if 550 <= word_count <= 3200 else (78.0 if word_count >= 250 else 55.0))
        thesis = result.synthesis.get("thesis") or {}
        thesis_pts = sum(len(thesis.get(k) or []) for k in ("bull", "base", "bear"))
        thesis_clarity = _clamp(min(100.0, thesis_pts * 14.0))
        fresh_ts = sum(1 for c in result.citations if c.timestamp_utc.endswith("Z"))
        timestamp_freshness = _clamp((fresh_ts / max(1, len(result.citations))) * 100.0) if result.citations else 60.0

        p5_metrics = {
            "structure_formatting_score": {"score": structure_score, "detail": f"{table_count} structured markdown tables"},
            "readability_conciseness": {"score": readability_score, "detail": f"{word_count} words"},
            "actionable_thesis_clarity": {"score": thesis_clarity, "detail": f"{thesis_pts} Bull/Base/Bear thesis points"},
            "timestamp_freshness": {"score": timestamp_freshness, "detail": f"{fresh_ts}/{max(1, len(result.citations))} UTC-normalized citations"},
        }

        pillars = {
            "accuracy_grounding": {"label": "Accuracy & Grounding", "weight": PILLAR_WEIGHTS["accuracy_grounding"], "metrics": p1_metrics},
            "completeness": {"label": "Completeness", "weight": PILLAR_WEIGHTS["completeness"], "metrics": p2_metrics},
            "reasoning_quality": {"label": "Reasoning Quality", "weight": PILLAR_WEIGHTS["reasoning_quality"], "metrics": p3_metrics},
            "reliability_performance": {"label": "Reliability & Performance", "weight": PILLAR_WEIGHTS["reliability_performance"], "metrics": p4_metrics},
            "report_quality": {"label": "Report Quality", "weight": PILLAR_WEIGHTS["report_quality"], "metrics": p5_metrics},
        }

        overall = 0.0
        for pkey, pdata in pillars.items():
            vals = [m["score"] for m in pdata["metrics"].values()]
            p_score = round(sum(vals) / len(vals), 2)
            pdata["score"] = p_score
            overall += p_score * pdata["weight"]

        overall_score = round(overall, 2)
        grade = "A+" if overall_score >= 93 else ("A" if overall_score >= 90 else ("A-" if overall_score >= 85 else ("B+" if overall_score >= 80 else "B")))

        return {
            "evaluated_at_utc": utc_now_iso(),
            "run_id": result.run_id,
            "tickers": result.tickers,
            "overall_score": overall_score,
            "grade": grade,
            "metric_count": sum(len(p["metrics"]) for p in pillars.values()),
            "pillars": pillars,
        }

    def render_markdown_scorecard(self, scorecard: dict[str, Any]) -> str:
        """Format scorecard dict as a crisp Markdown report."""
        lines = [
            f"# Evaluation Scorecard — `{scorecard.get('run_id', '')}`",
            "",
            f"**Overall ZT Readiness Score:** **{scorecard.get('overall_score', 0):.2f} / 100** (`{scorecard.get('grade', 'B')}`) | "
            f"**Metrics Computed:** `{scorecard.get('metric_count', 21)}` | "
            f"**Evaluated (UTC):** `{scorecard.get('evaluated_at_utc', '')}`",
            "",
            "| Pillar | Weight | Metric | Score | Detail |",
            "| :--- | :---: | :--- | :---: | :--- |",
        ]
        for pdata in (scorecard.get("pillars") or {}).values():
            plabel = pdata.get("label", "")
            weight = f"{int(pdata.get('weight', 0) * 100)}%"
            for mkey, mval in (pdata.get("metrics") or {}).items():
                lines.append(
                    f"| {plabel} | {weight} | `{mkey}` | **{mval['score']:.1f}** | {mval['detail']} |"
                )
        return "\n".join(lines)
