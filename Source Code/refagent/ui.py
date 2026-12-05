"""Local web UI: configure a run, watch the four agents work live, and inspect what each one contributed.

    python -m refagent ui            (or double-click start_ui.bat on Windows)

The server listens on 127.0.0.1 only. An API key typed into the page is kept in memory for the current
run and is never written to disk. Everything is Python standard library; the page works offline.
"""
from __future__ import annotations

import difflib
import json
import mimetypes
import os
import threading
import time
import traceback
import urllib.request
import webbrowser
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from .controller import FatalRunError, RefactoringController, RunConfig
from .java_analysis import analyze_source
from .llm import DEFAULT_MODELS, LLMError, make_llm
from .metrics import class_metrics, detect_smells, smell_count
from .project import ProjectIndex
from .report import summarize, write_reports

STATIC = Path(__file__).parent / "ui_static"
AGENTS = [("PlannerAgent", "planner"), ("RefactoringGeneratorAgent", "generator"),
          ("CompilerAgent", "compiler"), ("TestAgent", "tester")]
MODEL_CHOICES = {
    "ollama": ["qwen2.5-coder:7b", "qwen2.5-coder:14b"],
    "anthropic": ["claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"],
}
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50), "claude-opus-5-5": (4.0, 20.0)}


# --------------------------------------------------------------------------- analysis helpers
def analyze_project(project: Path) -> list[dict]:
    idx = ProjectIndex.build(project)
    rows = []
    for q in sorted(idx.main_files):
        info = idx.infos[q]
        if info.kind not in ("class", "enum"):
            continue
        sm = detect_smells(info)
        m = class_metrics(info)
        rows.append({"class": q, "name": q.split(".")[-1], "smells": smell_count(sm),
                     "smell_types": sorted({s["smell"] for s in sm}), "tests": len(idx.related_tests(q)),
                     "LOC": m["LOC"], "maxCC": m["maxCC"], "WMC": m["WMC"], "NOM": m["NOM"]})
    rows.sort(key=lambda r: (-r["smells"], r["name"]))
    return rows


def side_by_side(before: str, after: str, context: int = 3) -> list[dict]:
    """Rows for a two-column diff; long unchanged stretches are folded."""
    a, b = before.splitlines(), after.splitlines()
    rows: list[dict] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            n = i2 - i1
            if n > 2 * context + 2:
                for k in range(context):
                    rows.append({"t": "eq", "ln": i1 + k + 1, "l": a[i1 + k], "rn": j1 + k + 1, "r": b[j1 + k]})
                rows.append({"t": "fold", "n": n - 2 * context})
                for k in range(n - context, n):
                    rows.append({"t": "eq", "ln": i1 + k + 1, "l": a[i1 + k], "rn": j1 + k + 1, "r": b[j1 + k]})
            else:
                for k in range(n):
                    rows.append({"t": "eq", "ln": i1 + k + 1, "l": a[i1 + k], "rn": j1 + k + 1, "r": b[j1 + k]})
        else:
            left, right = a[i1:i2], b[j1:j2]
            for k in range(max(len(left), len(right))):
                row = {"t": "ch"}
                if k < len(left):
                    row.update(ln=i1 + k + 1, l=left[k])
                if k < len(right):
                    row.update(rn=j1 + k + 1, r=right[k])
                rows.append(row)
    return rows


def ollama_models(base: str = "http://localhost:11434") -> dict:
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=1.5) as r:
            data = json.loads(r.read().decode("utf-8"))
        return {"running": True, "models": [m["name"] for m in data.get("models", [])]}
    except Exception:
        return {"running": False, "models": []}


# --------------------------------------------------------------------------- one run
class RunSession:
    def __init__(self, sid: str, params: dict, out: Path):
        self.id, self.params, self.out = sid, params, out
        self.events: list[dict] = []
        self.lock = threading.Lock()
        self.status = "starting"  # starting | running | stopping | done | stopped | error
        self.error = ""
        self.ctl: RefactoringController | None = None
        self.llm = None
        self.started = time.time()
        self.finished: float | None = None
        self.report: dict | None = None

    def push(self, ev: dict) -> None:
        with self.lock:
            ev["seq"] = len(self.events)
            self.events.append(ev)

    def log(self, text: str) -> None:
        self.push({"kind": "log", "time": time.time(), "text": str(text)})

    def events_since(self, n: int) -> list[dict]:
        with self.lock:
            return self.events[n:]

    def state(self) -> dict:
        return {"id": self.id, "status": self.status, "error": self.error, "params": self.public_params(),
                "started": self.started, "finished": self.finished, "out": str(self.out),
                "has_report": self.report is not None}

    def public_params(self) -> dict:
        return {k: v for k, v in self.params.items() if k != "api_key"}

    # ------------------------------------------------------------------ worker
    def run(self) -> None:
        p = self.params
        try:
            script = None
            if p["provider"] == "scripted":  # recorded answers, for tests and offline demos of the UI
                script = json.loads(Path(p["script"]).read_text(encoding="utf-8"))
            self.llm = make_llm(p["provider"], p.get("model") if p["provider"] != "scripted" else None,
                                api_key=(p.get("api_key") or None) if p["provider"] == "anthropic" else None,
                                script=script)
            cfg = RunConfig(project=Path(p["project"]), output=self.out, build="auto",
                            budget=int(p.get("budget") or 5), classes=list(p.get("classes") or []),
                            mode=p.get("mode", "multi"), label="ui")
            self.ctl = RefactoringController(cfg, self.llm, log=self.log)
            self.ctl.listener = self.push
            self.status = "running"
            self.ctl.run()
            self.status = "done"
        except FatalRunError as e:
            self.status = "stopped" if "Stopped by the user" in str(e) else "error"
            self.error = str(e)
            self.log(str(e))
        except LLMError as e:
            self.status, self.error = "error", f"Model problem: {e}"
            self.log(self.error)
        except Exception as e:  # pragma: no cover - shown in the UI instead of crashing the server
            self.status, self.error = "error", f"{type(e).__name__}: {e}"
            self.log(traceback.format_exc())
        finally:
            self.finished = time.time()
            p.pop("api_key", None)  # forget the key once the run is over
            try:
                self.report = self.build_report()
            except Exception:
                self.log(traceback.format_exc())
            self.push({"kind": "run_end", "time": time.time(), "status": self.status, "error": self.error})

    # ------------------------------------------------------------------ results
    def build_report(self) -> dict | None:
        ctl, llm = self.ctl, self.llm
        if ctl is None or llm is None:
            return None
        results = ctl.results
        usage = {role: u.as_dict() for role, u in llm.usage.items()}
        usage["total"] = llm.total_usage().as_dict()
        price = PRICES.get(llm.model) if llm.provider == "anthropic" else None
        conf = {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(ctl.cfg).items()}
        conf.update(provider=llm.provider, model=llm.model)
        summary = (write_reports(self.out, results, usage, conf, ctl.final_check,
                                 *(price or (None, None))) if results
                   else summarize([], usage, conf, ctl.final_check))
        return {"summary": summary, "contributions": self.contributions(), "provider": llm.provider,
                "model": llm.model, "mode": ctl.cfg.mode, "budget": ctl.cfg.budget,
                "results": [asdict(r) for r in results], "final_check": ctl.final_check}

    def contributions(self) -> dict:
        ctl = self.ctl
        msgs = ctl.transcript.messages
        count = lambda t: sum(1 for m in msgs if m.type == t)  # noqa: E731
        usage = {role: u.as_dict() for role, u in self.llm.usage.items()}
        stats = ctl.agent_stats
        plans = [m.content.get("plan") or {} for m in msgs if m.type == "RefactoringPlan" and m.sender == "PlannerAgent"]
        tests_run = sum(int(m.content.get("tests_run") or 0) for m in msgs if m.type == "TestPass")
        rescued = [r.target_class for r in ctl.results if r.status.startswith("accepted") and r.attempts > 1]

        def common(name, role):
            s = stats.get(name, {})
            u = usage.get(role, {})
            return {"messages": s.get("messages", 0), "seconds": round(s.get("seconds", 0.0), 1),
                    "llm_calls": u.get("calls", 0),
                    "tokens": u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)}

        return {
            "planner": {**common("PlannerAgent", "planner"), "plans": len(plans),
                        "methods_targeted": sum(len(p.get("methods") or []) for p in plans),
                        "skipped_clean": count("NoRefactoringNeeded"),
                        "used": ctl.cfg.mode != "single"},
            "generator": {**common("RefactoringGeneratorAgent", "generator"),
                          "candidates": count("RefactoredCodeReady"),
                          "invalid": sum(1 for m in msgs if m.type == "GenerationFailed"
                                         and m.sender == "RefactoringGeneratorAgent"),
                          "revisions": sum(1 for m in msgs if m.type == "RefactoredCodeReady" and m.attempt_index > 0)},
            "compiler": {**common("CompilerAgent", "compiler"), "builds": stats.get("CompilerAgent", {}).get("messages", 0),
                         "errors_caught": count("CompileFixRequest")},
            "tester": {**common("TestAgent", "tester"), "test_runs": stats.get("TestAgent", {}).get("messages", 0),
                       "failures_caught": count("TestFixRequest"), "tests_executed": tests_run},
            "loop": {"rescued": rescued, "rejected_restored": sum(1 for r in ctl.results if r.status == "rejected")},
        }

    def class_detail(self, q: str) -> dict:
        ctl = self.ctl
        if ctl is None:
            return {}
        res = next((asdict(r) for r in ctl.results if r.target_class == q), None)
        msgs = [m for m in ctl.transcript.messages if m.target_class == q]
        original = getattr(ctl, "_originals", {}).get(q)
        after_file = self.out / "sources" / f"{q}.after.java"
        after, after_kind = None, None
        if after_file.exists():
            after, after_kind = after_file.read_text(encoding="utf-8"), "accepted"
        else:
            cands = [m for m in msgs if m.type == "RefactoredCodeReady"]
            if cands:
                after, after_kind = cands[-1].content.get("source"), "last_rejected_candidate"
        from .controller import message_summary
        timeline = [message_summary(m, 4000) for m in msgs]
        return {"class": q, "result": res, "timeline": timeline,
                "metrics_after_candidate": (class_metrics(analyze_source(after)) if after and after_kind != "accepted"
                                            else None),
                "after_kind": after_kind,
                "diff": side_by_side(original, after) if original is not None and after else None}


# --------------------------------------------------------------------------- server
class UIState:
    def __init__(self, root: Path):
        self.root = root  # the "Source Code" folder (where examples/ and refagent-eval/ live)
        self.sessions: dict[str, RunSession] = {}
        self.current: RunSession | None = None

    def projects(self) -> list[dict]:
        ex = self.root / "examples"
        out = []
        if ex.is_dir():
            for d in sorted(ex.iterdir()):
                if d.is_dir() and (d / "src").is_dir():
                    out.append({"name": d.name, "path": str(d.relative_to(self.root))})
        return out

    def evaluations(self) -> list[dict]:
        base = self.root / "refagent-eval"
        items = []
        if not base.is_dir():
            return items
        for d in sorted(base.iterdir(), reverse=True):
            f = d / "evaluation.json"
            if not f.exists():
                continue
            try:
                ev = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            S = ev.get("summaries", {})
            items.append({
                "folder": d.name, "provider": ev.get("provider"), "model": ev.get("model"),
                "generated": ev.get("generated"), "classes": len(ev.get("classes", [])), "budget": ev.get("budget"),
                "repeats": ev.get("repeats", 1), "configs": ev.get("configs", []), "labels": ev.get("labels", {}),
                "summaries": {c: {k: S[c].get(k) for k in ("classes_attempted", "classes_accepted",
                                                            "acceptance_rate_pct", "smell_reduction_pct",
                                                            "compile_pass_rate_pct", "llm_calls", "duration_s",
                                                            "estimated_cost_usd", "final_check_pass")}
                              for c in ev.get("configs", []) if c in S},
                "has_report": (d / "report.html").exists()})
        return items


def make_handler(state: UIState):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"RefAgentUI/{__version__}"

        def log_message(self, *args):  # keep the console quiet
            pass

        # ---------------------------------------------------------- helpers
        def _json(self, obj, code=200):
            body = json.dumps(obj, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path):
            if not path.is_file():
                return self._json({"error": "not found"}, 404)
            data = path.read_bytes()
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix in (".diff", ".md", ".java", ".jsonl", ".log"):
                ctype = "text/plain"
            self.send_response(200)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") else ""))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

        def _safe(self, base: Path, rel: str) -> Path | None:
            p = (base / unquote(rel)).resolve()
            return p if p == base.resolve() or base.resolve() in p.parents else None

        # ---------------------------------------------------------- GET
        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            path = u.path
            try:
                if path in ("/", "/index.html"):
                    return self._file(STATIC / "index.html")
                if path == "/api/info":
                    return self._json({
                        "version": __version__, "root": str(state.root), "projects": state.projects(),
                        "models": MODEL_CHOICES, "defaults": DEFAULT_MODELS, "ollama": ollama_models(),
                        "anthropic_key_in_env": bool(os.environ.get("ANTHROPIC_API_KEY")),
                        "current": state.current.state() if state.current else None})
                if path == "/api/analyze":
                    proj = self._project(q.get("project", [""])[0])
                    if proj is None:
                        return self._json({"error": "Project folder not found."}, 400)
                    return self._json({"project": str(proj), "classes": analyze_project(proj)})
                if path == "/api/events":
                    s = state.sessions.get(q.get("run", [""])[0])
                    if not s:
                        return self._json({"error": "unknown run"}, 404)
                    since = int(q.get("since", ["0"])[0])
                    return self._json({"state": s.state(), "events": s.events_since(since)})
                if path == "/api/report":
                    s = state.sessions.get(q.get("run", [""])[0])
                    if not s:
                        return self._json({"error": "unknown run"}, 404)
                    if s.report is None and s.ctl is not None and s.status in ("running", "stopping"):
                        # live preview while running
                        return self._json({"partial": True, "contributions": s.contributions(),
                                           "results": [asdict(r) for r in s.ctl.results]})
                    return self._json(s.report or {"error": "no report yet"})
                if path == "/api/class":
                    s = state.sessions.get(q.get("run", [""])[0])
                    if not s:
                        return self._json({"error": "unknown run"}, 404)
                    return self._json(s.class_detail(q.get("name", [""])[0]))
                if path == "/api/evaluations":
                    return self._json({"evaluations": state.evaluations()})
                if path.startswith("/eval/"):
                    f = self._safe(state.root / "refagent-eval", path[len("/eval/"):])
                    return self._file(f) if f else self._json({"error": "forbidden"}, 403)
                if path.startswith("/runs/"):
                    f = self._safe(state.root / "refagent-ui", path[len("/runs/"):])
                    return self._file(f) if f else self._json({"error": "forbidden"}, 403)
                return self._json({"error": "not found"}, 404)
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        def _project(self, raw: str) -> Path | None:
            if not raw:
                return None
            p = Path(raw)
            p = p if p.is_absolute() else state.root / p
            return p.resolve() if (p / "src").is_dir() or any(p.rglob("*.java")) else None

        # ---------------------------------------------------------- POST
        def do_POST(self):
            # a custom header forces a CORS preflight, so other web sites cannot drive this server
            if self.headers.get("X-RefAgent") != "1":
                return self._json({"error": "forbidden"}, 403)
            path = urlparse(self.path).path
            try:
                data = self._body()
                if path == "/api/check-llm":
                    llm = make_llm(data["provider"], data.get("model") or None,
                                   api_key=data.get("api_key") or None if data["provider"] == "anthropic" else None)
                    t0 = time.time()
                    text = llm.chat([{"role": "user", "content": "Reply with the single word: ready"}], role="check")
                    return self._json({"ok": True, "provider": llm.provider, "model": llm.model,
                                       "seconds": round(time.time() - t0, 1), "reply": text.strip()[:60]})
                if path == "/api/run":
                    if state.current and state.current.status in ("starting", "running", "stopping"):
                        return self._json({"error": "A run is already in progress."}, 409)
                    proj = self._project(data.get("project", ""))
                    if proj is None:
                        return self._json({"error": "Project folder not found."}, 400)
                    if not data.get("classes"):
                        return self._json({"error": "Select at least one class."}, 400)
                    sid = time.strftime("%Y%m%d-%H%M%S")
                    out = state.root / "refagent-ui" / f"{proj.name}-{sid}"
                    params = {"project": str(proj), "provider": data.get("provider", "ollama"),
                              "model": data.get("model"), "api_key": data.get("api_key"),
                              "classes": data["classes"], "budget": int(data.get("budget") or 5),
                              "mode": data.get("mode", "multi")}
                    if params["provider"] == "scripted":
                        script = Path(data.get("script") or "examples/demo_script.json")
                        params["script"] = str(script if script.is_absolute() else state.root / script)
                    s = RunSession(sid, params, out)
                    state.sessions[sid] = s
                    state.current = s
                    threading.Thread(target=s.run, daemon=True).start()
                    return self._json({"run": sid})
                if path == "/api/stop":
                    s = state.current
                    if s and s.ctl and s.status == "running":
                        s.ctl.request_stop()
                        s.status = "stopping"
                        s.log("Stop requested: the run stops after the current agent step.")
                    return self._json({"ok": True})
                return self._json({"error": "not found"}, 404)
            except (LLMError, KeyError, ValueError) as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

    return Handler


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    state = UIState(Path(root).resolve())
    server = None
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer((host, p), make_handler(state))
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit(f"No free port between {port} and {port + 19}.")
    server.daemon_threads = True
    url = f"http://{host}:{server.server_address[1]}/"
    print(f"RefAgent UI running at {url}  (press Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        if state.current and state.current.ctl:
            state.current.ctl.request_stop()
        server.server_close()
