"""Stage 5: the web UI server (API, live events, agent contributions, safety checks)."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from refagent.ui import UIState, analyze_project, make_handler, side_by_side

from test_loop import ROOT, needs_java


def start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(UIState(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=30) as r:
        return json.loads(r.read())


def post(base, path, body, header=True):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **({"X-RefAgent": "1"} if header else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_analyze_and_diff_helpers():
    rows = analyze_project(ROOT / "examples" / "benchmark")
    assert len(rows) == 11 and rows[0]["smells"] >= rows[-1]["smells"]
    diff = side_by_side("a\nb\nc\n" + "x\n" * 20 + "d\n", "a\nB\nc\n" + "x\n" * 20 + "d\ne\n")
    kinds = [r["t"] for r in diff]
    assert "ch" in kinds and "fold" in kinds and diff[-1].get("r") == "e"


def test_page_info_and_safety():
    srv, base = start_server()
    try:
        page = urllib.request.urlopen(base + "/", timeout=10).read().decode()
        assert "RefAgent" in page and "<script>" in page
        info = get(base, "/api/info")
        assert {p["name"] for p in info["projects"]} >= {"benchmark", "shop"}
        assert "api_key" not in json.dumps(info)
        code, _ = post(base, "/api/run", {"project": "examples/shop"}, header=False)
        assert code == 403                     # other web sites cannot start runs
        try:
            urllib.request.urlopen(base + "/eval/..%2f..%2frefagent%2fui.py", timeout=10)
            assert False, "path traversal should be refused"
        except urllib.error.HTTPError as e:
            assert e.code in (403, 404)
    finally:
        srv.shutdown()


@needs_java
def test_live_run_reports_agent_contributions(tmp_path):
    srv, base = start_server()
    try:
        code, r = post(base, "/api/run", {"project": "examples/shop", "provider": "scripted", "mode": "multi",
                                          "classes": ["com.example.shop.OrderService"], "budget": 5,
                                          "api_key": "sk-ant-secret-should-not-leak"})
        assert code == 200
        run = r["run"]
        kinds, since = set(), 0
        for _ in range(240):
            ev = get(base, f"/api/events?run={run}&since={since}")
            since += len(ev["events"])
            kinds |= {e["kind"] for e in ev["events"]}
            if ev["state"]["status"] in ("done", "error", "stopped") and "run_end" in kinds:
                break
            time.sleep(0.5)
        assert ev["state"]["status"] == "done", ev["state"]
        assert {"agent_start", "agent_done", "message", "class_done", "final_check"} <= kinds
        rep = get(base, f"/api/report?run={run}")
        c = rep["contributions"]
        assert c["compiler"]["errors_caught"] == 1 and c["tester"]["failures_caught"] == 1
        assert c["generator"]["candidates"] == 3 and c["loop"]["rescued"] == ["com.example.shop.OrderService"]
        assert rep["summary"]["classes_accepted"] == 1
        detail = get(base, f"/api/class?run={run}&name=com.example.shop.OrderService")
        assert detail["after_kind"] == "accepted" and any(r["t"] == "ch" for r in detail["diff"])
        assert "sk-ant-secret" not in json.dumps(get(base, "/api/info"))
        out = ROOT / "refagent-ui"
        assert not any("sk-ant-secret" in f.read_text(errors="ignore") for f in out.rglob("*") if f.is_file())
    finally:
        srv.shutdown()
