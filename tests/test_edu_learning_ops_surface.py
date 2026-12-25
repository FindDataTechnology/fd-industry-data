"""教育方案 ops 读面契约：公开只读、聚合无个人明细、评估与监控指标真实。"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from edu_learning.ops_report import build_ops_report, build_evaluation_snapshot


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_ops_report_is_aggregate_and_deterministic(tmp_path):
    evidence = tmp_path / "evidence.jsonl"
    evidence.write_text(
        "\n".join(
            [
                json.dumps({"learner": "secret-learner-a", "kind": "attempt", "kc": "lim.intro",
                            "correct": True, "at": 1000.0, "source": "test",
                            "meta": {"slow": False}}),
                json.dumps({"learner": "secret-learner-b", "kind": "attempt", "kc": "lim.intro",
                            "correct": False, "at": 1001.0, "source": "test",
                            "meta": {"slow": True}}),
                json.dumps({"learner": "secret-learner-b", "kind": "turn", "kc": "lim.intro",
                            "correct": None, "at": 1002.0, "source": "test", "meta": {}}),
            ]
        ) + "\n",
        encoding="utf-8",
    )
    rep = build_ops_report(tmp_path, now=1700000000.0)
    assert rep["schema"] == "solution-ops/v1"
    assert rep["domain"] == "education"
    assert rep["available"] is True

    ev = rep["evaluation"]
    assert ev["simulated"] is True and ev["status"] == "pass"
    assert ev["disclosure"]["all_match_expectation"] is True
    synth = ev["synthetic_learning"]
    assert synth["kc_count"] == 208 and synth["error_count"] == 46
    assert synth["negative_control_gap"] >= synth["threshold"]
    assert synth["deterministic"] is True

    mon = rep["monitoring"]
    assert mon["health"]["graph_valid"] is True
    assert mon["graph"]["knowledge_points"] == 208
    assert mon["graph"]["prereq_edges"] == {"hard": 279, "soft": 25, "total": 304}
    assert mon["policy"]["mastery_threshold"] == 0.75
    assert mon["policy"]["slow_seconds"] == 90.0
    usage = mon["usage"]
    assert usage["learners"] == 2
    assert usage["evidence_rows"] == 3
    assert usage["attempts"] == 2
    assert usage["correct_rate"] == 0.5
    assert usage["slow_attempts"] == 1

    metrics = {m["id"]: m for m in rep["metrics"]}
    assert metrics["graph_valid"]["status"] == "pass"
    assert metrics["disclosure_calibration"]["status"] == "pass"
    assert metrics["synthetic_gap"]["status"] == "pass"
    serialized = json.dumps(rep, ensure_ascii=False)
    assert "secret-learner-a" not in serialized and "secret-learner-b" not in serialized


def test_ops_evaluation_snapshot_is_reproducible():
    a = build_evaluation_snapshot()
    b = build_evaluation_snapshot()
    assert a["disclosure"] == b["disclosure"]
    assert a["synthetic_learning"]["per_version_mean"] == b["synthetic_learning"]["per_version_mean"]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("edu_learn_ops")
    port = _free_port()
    env = dict(os.environ, EDU_LEARNING_DATA=str(data_dir), EDU_LEARNING_PORT=str(port))
    proc = subprocess.Popen(
        [sys.executable, "-m", "edu_learning_mcp.server"], env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    try:
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.15)
        else:
            pytest.fail("edu ops server did not start")
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_ops_route_is_public_cors_and_no_cookie(base_url):
    req = urllib.request.Request(base_url + "/learn/api/ops", headers={"Origin": "null"})
    with urllib.request.urlopen(req, timeout=15) as r:
        assert r.status == 200
        assert r.headers.get("access-control-allow-origin") == "*"
        assert r.headers.get("set-cookie") is None
        body = json.loads(r.read().decode("utf-8"))
    assert body["domain"] == "education" and body["available"] is True
    assert body["evaluation"]["disclosure"]["all_match_expectation"] is True
    assert body["monitoring"]["graph"]["knowledge_points"] == 208
    assert any(m["id"] == "synthetic_gap" for m in body["metrics"])
    assert body["monitoring"]["usage"]["storage_available"] is True