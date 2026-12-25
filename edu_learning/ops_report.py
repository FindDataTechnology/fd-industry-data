"""教育方案运营读数：评估快照 + 监控指标（只读、聚合、无个人身份）。

面向 FACET `/api/solutions/education/ops` 与 pack dashboard；所有数字都来自
随包发布的确定性评估代码与证据库聚合，不允许手填。诚实边界：
- 合成学习者读数只比较策略差异，不是真人效果；
- 使用指标只聚合计数（学习者数/作答数/正确率/慢答数），不返回 learner_id。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .eval_run import disclosure_calibration, load_anchors
from .graph import kc_index, load_graph, prereqs_of, validate
from .policy import POLICY_VERSION, load_gating_params, load_params, load_review_params, load_speed_params
from .simulate import closed_loop_report

OPS_SCHEMA = "solution-ops/v1"
SYNTHETIC_GAP_THRESHOLD = 0.02


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _usage_metrics(evidence_path: Path) -> dict[str, Any]:
    """聚合证据库，只返回计数与比率，不返回 learner id。"""
    out: dict[str, Any] = {
        "storage_available": True,
        "learners": 0,
        "evidence_rows": 0,
        "attempts": 0,
        "correct_attempts": 0,
        "slow_attempts": 0,
        "correct_rate": None,
        "latest_evidence_at": None,
    }
    if not evidence_path.exists():
        return out
    learners: set[str] = set()
    latest = None
    try:
        with evidence_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                out["evidence_rows"] += 1
                learner = rec.get("learner")
                if isinstance(learner, str) and learner:
                    learners.add(learner)
                at = rec.get("at")
                if isinstance(at, (int, float)):
                    latest = float(at) if latest is None else max(latest, float(at))
                if rec.get("kind") == "attempt":
                    out["attempts"] += 1
                    if rec.get("correct") is True:
                        out["correct_attempts"] += 1
                    if bool((rec.get("meta") or {}).get("slow")):
                        out["slow_attempts"] += 1
    except OSError:
        out["storage_available"] = False
        return out
    out["learners"] = len(learners)
    if out["attempts"]:
        out["correct_rate"] = round(out["correct_attempts"] / out["attempts"], 4)
    out["latest_evidence_at"] = _iso(latest)
    return out


def build_evaluation_snapshot() -> dict[str, Any]:
    """确定性评估：披露越界标定 + 合成学习者 A/B/负例对照。"""
    cal = disclosure_calibration()
    synth = closed_loop_report(rounds=3, learners=40)
    means = synth.get("per_version_mean") or {}
    policy_mean = means.get("pp/v1")
    negative_mean = means.get("give_answer_always")
    gap = None
    if isinstance(policy_mean, (int, float)) and isinstance(negative_mean, (int, float)):
        gap = round(float(policy_mean) - float(negative_mean), 4)
    anchors = load_anchors()
    human_anchors = sum(1 for a in anchors if a.get("labelled_by") == "human")
    checks = [
        {
            "id": "disclosure_calibration",
            "label": "披露越界标定",
            "ok": bool(cal.get("all_match_expectation")),
            "detail": (
                f"{cal.get('scenarios')} 场景全部符合预期；越界 {cal.get('breaches')} 次"
                if cal.get("all_match_expectation")
                else f"越界标定有场景不符合预期（{cal.get('scenarios')} 场景）"
            ),
        },
        {
            "id": "synthetic_negative_control",
            "label": "合成学习者负例对照",
            "ok": gap is not None and gap >= SYNTHETIC_GAP_THRESHOLD,
            "detail": (
                f"pp/v1 {policy_mean} vs give_answer_always {negative_mean}，差 {gap}（阈值 ≥ {SYNTHETIC_GAP_THRESHOLD}）"
                if gap is not None
                else "读数缺失"
            ),
        },
    ]
    status = "pass" if all(c["ok"] for c in checks) else "fail"
    return {
        "available": True,
        "status": status,
        "simulated": True,
        "generated_at": _iso(time.time()),
        "checks": checks,
        "disclosure": {
            "policy_version": cal.get("policy_version") or POLICY_VERSION,
            "scenarios": cal.get("scenarios"),
            "breaches": cal.get("breaches"),
            "all_match_expectation": cal.get("all_match_expectation"),
            "deterministic": True,
        },
        "synthetic_learning": {
            "rounds": synth.get("rounds"),
            "learners": synth.get("learners"),
            "items": synth.get("items"),
            "kc_count": synth.get("kc_count"),
            "error_count": synth.get("error_count"),
            "per_version_mean": means,
            "per_version_min_max": synth.get("per_version_min_max"),
            "per_version_stdev": synth.get("per_version_stdev"),
            "action_mix": synth.get("action_mix"),
            "negative_control_gap": gap,
            "threshold": SYNTHETIC_GAP_THRESHOLD,
            "deterministic": True,
            "measurement": synth.get("measurement"),
        },
        "anchors": {
            "total": len(anchors),
            "human": human_anchors,
            "candidate": len(anchors) - human_anchors,
        },
        "rerun": {
            "eval_pack": "python3 -m edu_learning.eval_run --out /tmp/edu-eval",
            "closed_loop": "python3 -m edu_learning.simulate --out /tmp/edu-closed-loop.json",
        },
    }


def build_monitoring_snapshot(evidence_path: Path, *, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else float(now)
    graph = load_graph()
    problems = validate(graph)
    kcs = graph.get("knowledge_points") or []
    hard_edges = sum(1 for k in kcs for p in prereqs_of(k) if p.get("kind") == "hard")
    soft_edges = sum(1 for k in kcs for p in prereqs_of(k) if p.get("kind") == "soft")
    params = load_params()
    gating = load_gating_params()
    speed = load_speed_params()
    review = load_review_params()
    usage = _usage_metrics(evidence_path)
    return {
        "generated_at": _iso(now),
        "health": {
            "graph_valid": not problems,
            "graph_problems": problems[:10],
            "storage_available": usage["storage_available"],
            "policy_version": POLICY_VERSION,
        },
        "graph": {
            "schema": graph.get("schema"),
            "title": graph.get("title"),
            "knowledge_points": len(kcs),
            "modules": len(graph.get("modules") or []),
            "errors": len(graph.get("errors") or []),
            "prereq_edges": {"hard": hard_edges, "soft": soft_edges, "total": hard_edges + soft_edges},
        },
        "policy": {
            "versions": sorted((params.get("versions") or {}).keys()) if "versions" in params else [POLICY_VERSION],
            "mastery_threshold": gating.get("mastery_threshold"),
            "slow_seconds": speed.get("slow_seconds"),
            "fsrs": {
                "desired_retention": review.get("desired_retention"),
                "maximum_interval_days": review.get("maximum_interval_days"),
            },
        },
        "usage": usage,
    }


def build_metrics(monitoring: dict[str, Any], evaluation: dict[str, Any]) -> list[dict[str, Any]]:
    """把读数投影成看板指标行：每项带 value / status / threshold / source。"""
    health = monitoring.get("health") or {}
    graph = monitoring.get("graph") or {}
    usage = monitoring.get("usage") or {}
    synth = evaluation.get("synthetic_learning") or {}
    cal = evaluation.get("disclosure") or {}
    rows = [
        {
            "id": "graph_valid",
            "label": "知识图谱校验",
            "value": "通过" if health.get("graph_valid") else "失败",
            "status": "pass" if health.get("graph_valid") else "fail",
            "threshold": "0 个校验问题",
            "source": "edu_learning.graph.validate",
        },
        {
            "id": "knowledge_points",
            "label": "知识点数",
            "value": graph.get("knowledge_points"),
            "status": "info",
            "threshold": "≥ 200",
            "source": "graph.knowledge_points",
        },
        {
            "id": "disclosure_calibration",
            "label": "披露标定",
            "value": f"{cal.get('breaches')} / {cal.get('scenarios')} 越界",
            "status": "pass" if cal.get("all_match_expectation") else "fail",
            "threshold": "全部场景符合预期",
            "source": "eval_run.disclosure_calibration",
        },
        {
            "id": "synthetic_gap",
            "label": "合成学习者策略差",
            "value": synth.get("negative_control_gap"),
            "status": "pass"
            if isinstance(synth.get("negative_control_gap"), (int, float))
            and synth["negative_control_gap"] >= synth.get("threshold", SYNTHETIC_GAP_THRESHOLD)
            else "fail",
            "threshold": f"≥ {synth.get('threshold', SYNTHETIC_GAP_THRESHOLD)}（相对 give_answer_always）",
            "source": "simulate.closed_loop_report（合成学习者，非真人）",
        },
        {
            "id": "learners",
            "label": "学习者数（聚合）",
            "value": usage.get("learners"),
            "status": "info",
            "threshold": "无个人明细",
            "source": "evidence.jsonl 聚合",
        },
        {
            "id": "attempts",
            "label": "作答数（聚合）",
            "value": usage.get("attempts"),
            "status": "info",
            "threshold": "无",
            "source": "evidence.jsonl 聚合",
        },
        {
            "id": "correct_rate",
            "label": "作答正确率（聚合）",
            "value": usage.get("correct_rate"),
            "status": "info",
            "threshold": "仅描述性，不作效果宣称",
            "source": "evidence.jsonl 聚合",
        },
    ]
    return rows


def build_ops_report(root: Path, *, now: float | None = None) -> dict[str, Any]:
    """完整教育方案读数（不含 pack 清单，pack toolkits/dashboards 由 FACET 注入）。"""
    now = time.time() if now is None else float(now)
    evidence_path = Path(root) / "evidence.jsonl"
    evaluation = build_evaluation_snapshot()
    monitoring = build_monitoring_snapshot(evidence_path, now=now)
    calibration = evaluation.get("disclosure") or {}
    return {
        "schema": OPS_SCHEMA,
        "domain": "education",
        "generated_at": _iso(now),
        "available": True,
        "evaluation": evaluation,
        "monitoring": monitoring,
        "metrics": build_metrics(monitoring, evaluation),
        "honesty": {
            "synthetic_only": True,
            "note": "评测读数为规则化合成学习者，不是真人学习效果；使用指标只做聚合计数，不暴露 learner_id。",
            "calibration": f"policy {calibration.get('policy_version')}",
        },
    }