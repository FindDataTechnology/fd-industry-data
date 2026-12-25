"""学生可见面（P1-3）契约测试：/learn 页面、匿名 cookie 身份、plan/turn/attempt 闭环。"""
from __future__ import annotations

import http.cookiejar
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from edu_learning_mcp.student_surface import (
    COOKIE_NAME, learner_from_cookie, new_learner_id,
)


# ── 身份（cookie）工具 ────────────────────────────────────────────────────
def test_new_learner_id_is_32_hex():
    a, b = new_learner_id(), new_learner_id()
    assert re.fullmatch(r"[0-9a-f]{32}", a)
    assert a != b


class _FakeReq:
    def __init__(self, cookies):
        self.cookies = cookies


def test_cookie_accepts_only_valid_32_hex():
    good = "a" * 32
    assert learner_from_cookie(_FakeReq({COOKIE_NAME: good})) == good
    for bad in ("", "short", "G" * 32, "../etc/passwd", "a" * 31, "a" * 33):
        got = learner_from_cookie(_FakeReq({COOKIE_NAME: bad}))
        assert got != bad and re.fullmatch(r"[0-9a-f]{32}", got)


# ── 真实 HTTP 服务闭环 ────────────────────────────────────────────────────
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("edu_learn_web")
    port = _free_port()
    env = dict(os.environ, EDU_LEARNING_DATA=str(data_dir), EDU_LEARNING_PORT=str(port))
    proc = subprocess.Popen(
        [sys.executable, "-m", "edu_learning_mcp.server"], env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.15)
        else:
            pytest.fail("student surface server did not start")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


class Client:
    def __init__(self, base: str):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, path: str):
        try:
            with self.opener.open(self.base + path, timeout=10) as r:
                body = r.read().decode("utf-8")
                return r.status, body
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def post(self, path: str, payload, content_type="application/json"):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": content_type}, method="POST")
        try:
            with self.opener.open(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def cookie(self, name=COOKIE_NAME):
        return next((c.value for c in self.jar if c.name == name), None)


def test_page_serves_html_and_sets_anonymous_cookie(base_url):
    c = Client(base_url)
    status, html = c.get("/learn")
    assert status == 200
    assert "启材 · 学习页" in html and "/learn/api/" in html
    lid = c.cookie()
    assert lid and re.fullmatch(r"[0-9a-f]{32}", lid)


def test_overview_returns_graph_state_and_suggested_kc(base_url):
    c = Client(base_url)
    c.get("/learn")
    status, body = c.get("/learn/api/overview")
    assert status == 200
    d = json.loads(body)
    assert len(d["knowledge_points"]) == 208
    assert len(d["modules"]) == 5
    assert d["suggested_kc"] == "lim.intro"
    assert d["kc"]["id"] == "lim.intro"
    assert d["kc"]["prereqs"] == []
    assert d["mastery"]["rules_version"] == "lm-rules/v2"
    assert d["mastery"]["mastery"] == 0.5
    assert d["plan"]["action"] is not None
    assert d["due"]["due_count"] == 0 and d["due"]["total_cards"] == 0


def test_full_student_loop_plan_turn_attempt_refresh(base_url):
    c = Client(base_url)
    c.get("/learn")

    # 1) attempt：答对（慢答 200s → 弱掌握 0.4 权重）
    st, d = c.post("/learn/api/attempt", {"kc": "lim.intro", "correct": True, "elapsed": 200})
    assert st == 200
    assert d["attempt"]["ok"] is True and d["attempt"]["slow"] is True
    assert d["attempt"]["mastery"] == pytest.approx(0.5833, abs=1e-4)
    assert d["state"]["evidence_count"] == 1 and d["state"]["slow_attempts"] == 1

    # 2) 刷新 overview：掌握度与到期卡都变了
    st, body = c.get("/learn/api/overview?kc=lim.intro")
    ov = json.loads(body)
    assert ov["mastery"]["mastery"] == pytest.approx(0.583333, abs=1e-5)
    assert ov["due"]["total_cards"] == 1

    # 3) plan：越界/未解锁知识点 alg.factor 被硬先修门控拦住
    st, d = c.post("/learn/api/plan", {"kc": "alg.factor", "learner_text": "我不懂"})
    assert st == 200
    assert d["plan"]["action"] is None
    assert d["plan"]["blocked_by_prereq"] == ["lim.laws_product"]

    # 4) turn：门控拦住时 turn 返回 blocked_by_prereq，不落证据
    st, d = c.post("/learn/api/turn", {"kc": "alg.factor", "learner_text": "不懂",
                                       "tutor_text": "先看条件"})
    assert st == 200 and d["turn"]["error"] == "blocked_by_prereq"

    # 5) turn：已解锁知识点上导师直接给答案 → 披露越界
    st, d = c.post("/learn/api/turn", {"kc": "lim.intro", "learner_text": "我不懂",
                                       "tutor_text": "所以答案是：x=3", "correct": False})
    assert st == 200 and d["turn"]["breached"] is True
    assert d["state"]["mastery"] < 0.583333  # 追加一次答错，掌握度下降

    # 6) 解锁链路：两次快速答对 lim.laws_product → 0.75 → alg.factor 解锁
    c.post("/learn/api/attempt", {"kc": "lim.laws_product", "correct": True, "elapsed": 10})
    st, d = c.post("/learn/api/attempt", {"kc": "lim.laws_product", "correct": True, "elapsed": 10})
    assert st == 200 and d["attempt"]["mastery"] == pytest.approx(0.75, abs=1e-3)
    st, d = c.post("/learn/api/plan", {"kc": "alg.factor", "learner_text": "现在呢"})
    assert d["plan"]["blocked_by_prereq"] == [] and d["plan"]["action"] is not None


def test_two_browsers_are_isolated_and_client_cannot_choose_learner(base_url):
    a, b = Client(base_url), Client(base_url)
    a.get("/learn"); b.get("/learn")
    assert a.cookie() != b.cookie()

    # 客户端夹带 learner_id 参数无效：证据仍记在自己 cookie 名下
    st, _ = a.post("/learn/api/attempt", {"kc": "lim.intro", "correct": True,
                                          "learner_id": b.cookie()})
    assert st == 200
    st, body = a.get("/learn/api/overview?kc=lim.intro")
    assert json.loads(body)["state"].get("lim.intro", {}).get("evidence_count") == 1
    st, body = b.get("/learn/api/overview?kc=lim.intro")
    assert "lim.intro" not in json.loads(body)["state"]


def test_forged_cookie_gets_new_learner(base_url):
    req = urllib.request.Request(base_url + "/learn/api/overview",
                                 headers={"Cookie": f"{COOKIE_NAME}=../evil"})
    with urllib.request.urlopen(req, timeout=10) as r:
        set_cookie = r.headers.get("set-cookie", "")
        body = json.loads(r.read().decode("utf-8"))
    m = re.search(r"edu_learner=([0-9a-f]{32})", set_cookie)
    assert m and m.group(1) != "../evil"
    assert body["mastery"]["evidence_count"] == 0


def test_bad_requests_are_rejected(base_url):
    c = Client(base_url)
    c.get("/learn")
    st, d = c.post("/learn/api/attempt", {"kc": "no.such.kc", "correct": True})
    assert st == 400 and d["error"] == "unknown_kc"
    st, d = c.post("/learn/api/attempt", {"kc": "lim.intro", "correct": "yes"})
    assert st == 400 and d["error"] == "correct_must_be_bool"
    st, d = c.post("/learn/api/attempt", {"kc": "lim.intro", "correct": True, "elapsed": -1})
    assert st == 400 and d["error"] == "bad_elapsed"
    st, d = c.post("/learn/api/attempt", {"kc": "lim.intro", "correct": False, "error": "e.fake"})
    assert st == 400 and d["error"] == "unknown_error_label"
    st, d = c.post("/learn/api/turn", {"kc": "lim.intro", "tutor_text": "  "})
    assert st == 400 and d["error"] == "tutor_text_required"
    st, d = c.post("/learn/api/plan", {"kc": "lim.intro"}, content_type="text/plain")
    assert st == 415 and d["error"] == "require_application_json"


def test_student_surface_exposes_no_delete_or_catalog_write_routes(base_url):
    c = Client(base_url)
    c.get("/learn")
    for path in ("/learn/api/delete", "/learn/api/edu_subscribe", "/learn/api/export"):
        st, _ = c.get(path)
        assert st == 404, f"{path} must not exist on student surface"