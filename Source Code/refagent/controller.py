"""Workflow controller: routes messages between agents and owns the workspace.

For each target class:
  PlanRequest -> Planner -> RefactoringPlan -> Generator -> RefactoredCodeReady
  -> Compiler -> CompileSuccess -> Tester -> TestPass -> accept
with CompileFixRequest / TestFixRequest / GenerationFailed routed back to the
Generator. Compile and test failures share one budget of N attempts (default 20).
"""
from __future__ import annotations

import difflib
import json
import random
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .agents import CompilerAgent, PlannerAgent, RefactoringGeneratorAgent, TestAgent
from .build import BuildBackend, JavacBackend, MavenBackend, find_junit_classpath
from .java_analysis import analyze_source, estimate_tokens
from .llm import LLMClient, LLMError
from .messages import Message, Transcript
from .metrics import (class_metrics, detect_refactorings, detect_smells, method_metrics, smell_count,
                      smell_reduction_rate)
from .project import ProjectIndex


@dataclass
class RunConfig:
    project: Path
    output: Path
    build: str = "auto"                 # auto | maven | javac
    classpath: list[str] = field(default_factory=list)
    maven_args: list[str] = field(default_factory=list)
    budget: int = 20
    max_class_tokens: int = 4096
    context_tokens: int = 6000
    max_related_tests: int = 25
    classes: list[str] = field(default_factory=list)
    max_classes: int | None = None
    sample: int | None = None
    seed: int = 7
    allow_untested: bool = False
    summarize_failures: bool = True
    in_place: bool = False
    git_commit: bool = False
    timeout: int = 900
    test_timeout: int = 180
    mode: str = "multi"                 # multi = four agents + feedback loop; single = one-shot baseline
    use_context: bool = True            # False = ablation without dependent-class context
    final_check: bool = True            # run the whole test suite on the refactored copy at the end
    label: str = ""                     # name of this configuration in evaluation reports


@dataclass
class ClassResult:
    target_class: str
    status: str                 # accepted | rejected | skipped_* | planning_failed | tool_failure | llm_error
    reason: str = ""
    attempts: int = 0
    compile_failures: int = 0
    test_failures: int = 0
    generation_failures: int = 0
    first_attempt_compiled: bool | None = None
    tests: list[str] = field(default_factory=list)
    verified_by_tests: bool = False
    plan: dict | None = None
    metrics_before: dict | None = None
    metrics_after: dict | None = None
    smells_before: int | None = None
    smells_after: int | None = None
    smell_reduction_rate: float | None = None
    duration_s: float = 0.0
    diff_file: str | None = None
    refactorings: dict | None = None
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class FatalRunError(RuntimeError):
    pass


def message_summary(m: Message, limit: int = 1500) -> dict:
    """A compact view of a message for live displays (no full source code)."""
    c = m.content or {}
    text = ""
    if m.type == "RefactoringPlan" and isinstance(c.get("plan"), dict):
        p = c["plan"]
        parts = [p.get("class_instruction") or ""]
        parts += [f"{x.get('name')}: {x.get('instruction', '')}" for x in p.get("methods", [])
                  if isinstance(x, dict) and x.get("refactor", True)]
        text = "\n".join(t for t in parts if t)
    elif m.type == "NoRefactoringNeeded":
        text = "The class does not need refactoring."
    else:
        for k in ("summary", "reason", "details"):
            if c.get(k):
                text = str(c[k])
                break
    extra = {}
    if c.get("failing_tests"):
        extra["failing_tests"] = c["failing_tests"][:10]
    if c.get("tests_run") is not None:
        extra["tests_run"] = c["tests_run"]
    if m.type == "RefactoredCodeReady" and c.get("source"):
        extra["lines"] = c["source"].count("\n") + 1
    return {"id": m.id, "type": m.type, "performative": m.performative, "sender": m.sender,
            "receiver": m.receiver, "target_class": m.target_class, "attempt": m.attempt_index + 1,
            "timestamp": m.timestamp, "text": text[:limit], **extra}


class RefactoringController:
    def __init__(self, cfg: RunConfig, llm: LLMClient, log=print) -> None:
        self.cfg = cfg
        self.llm = llm
        self.log = log
        self.out = Path(cfg.output).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.transcript = Transcript(self.out / "transcript.jsonl")
        self.results: list[ClassResult] = []
        self.workspace = self._prepare_workspace()
        self.index = ProjectIndex.build(self.workspace)
        self.backend = self._make_backend()
        if cfg.mode == "single":
            cfg.budget = 1
            cfg.summarize_failures = False
        self.final_check: dict | None = None
        self.planner = PlannerAgent(llm)
        self.generator = RefactoringGeneratorAgent(llm)
        self.compiler = CompilerAgent(llm, self.backend, cfg.summarize_failures)
        self.tester = TestAgent(llm, self.backend, cfg.summarize_failures)
        self._baseline_tests: dict[tuple, bool] = {}
        # live observers (the web UI): listener(event: dict) gets every message and progress step
        self.listener = None
        self.stop_requested = False
        self.agent_stats: dict[str, dict] = {}
        self.transcript.on_log = lambda m: self._emit("message", message=message_summary(m))

    def _emit(self, kind: str, **data) -> None:
        if self.listener:
            try:
                self.listener({"kind": kind, "time": time.time(), **data})
            except Exception:  # an observer must never break a run
                pass

    def request_stop(self) -> None:
        self.stop_requested = True

    # ------------------------------------------------------------- setup
    def _prepare_workspace(self) -> Path:
        src = Path(self.cfg.project).resolve()
        if not src.is_dir():
            raise FatalRunError(f"Project directory not found: {src}")
        if self.cfg.in_place:
            return src
        ws = self.out / "workspace"
        if ws.exists():
            shutil.rmtree(ws)
        shutil.copytree(src, ws, ignore=shutil.ignore_patterns("target", "build", ".refagent-build", ".gradle"),
                        symlinks=True)
        return ws

    def _make_backend(self) -> BuildBackend:
        kind = self.cfg.build
        if kind == "auto":
            has_maven = (self.workspace / "mvnw").exists() or (self.workspace / "mvnw.cmd").exists() \
                or shutil.which("mvn") is not None
            kind = "maven" if (self.workspace / "pom.xml").exists() and has_maven else "javac"
        if kind == "maven":
            backend = MavenBackend(self.workspace, self.cfg.maven_args, self.cfg.timeout)
        else:
            cp = self.cfg.classpath or find_junit_classpath()
            backend = JavacBackend(self.workspace, self.index.source_roots(False), self.index.source_roots(True),
                                   cp, self.cfg.timeout)
        backend.test_timeout = self.cfg.test_timeout
        return backend

    PROGRESS = {"RefactoringPlan": "plan ready", "RefactoredCodeReady": "candidate written",
                "CompileSuccess": "compiles", "CompileFixRequest": "compile error, back to the Generator",
                "TestPass": "tests pass", "TestFixRequest": "tests fail, back to the Generator"}

    def _send(self, agent, msg: Message) -> Message:
        if self.stop_requested:
            raise FatalRunError("Stopped by the user.")
        self.transcript.log(msg)
        self._emit("agent_start", agent=agent.name, target_class=msg.target_class, attempt=msg.attempt_index + 1)
        t0 = time.time()
        reply = agent.handle(msg)
        took = time.time() - t0
        st = self.agent_stats.setdefault(agent.name, {"messages": 0, "seconds": 0.0, "outcomes": {}})
        st["messages"] += 1
        st["seconds"] = round(st["seconds"] + took, 2)
        st["outcomes"][reply.type] = st["outcomes"].get(reply.type, 0) + 1
        self.transcript.log(reply)
        self._emit("agent_done", agent=agent.name, target_class=msg.target_class, outcome=reply.type,
                   seconds=round(took, 1))
        note = self.PROGRESS.get(reply.type)
        if note:
            self.log(f"      {time.strftime('%H:%M:%S')}  {note} ({time.time() - t0:.0f}s)")
        return reply

    # ------------------------------------------------------------- selection
    def select_classes(self) -> list[str]:
        if self.cfg.classes:
            chosen = []
            for name in self.cfg.classes:
                q = self.index.resolve(name)
                if q is None:
                    self.log(f"  ! could not resolve class '{name}' (ambiguous or not found)")
                else:
                    chosen.append(q)
        else:
            chosen = sorted(q for q in self.index.main_files if self.index.infos[q].kind in ("class", "enum"))
        if self.cfg.sample and self.cfg.sample < len(chosen):
            chosen = sorted(random.Random(self.cfg.seed).sample(chosen, self.cfg.sample))
        if self.cfg.max_classes:
            chosen = chosen[: self.cfg.max_classes]
        return chosen

    # ------------------------------------------------------------- main loop
    def run(self) -> list[ClassResult]:
        self.log(f"Workspace: {self.workspace}")
        self.log(f"Build backend: {self.backend.name}")
        base = self.backend.compile()
        if not base.success and base.environment_error and self.cfg.build == "auto" \
                and self.backend.name == "maven":
            self.log("Maven could not run here (environment problem); falling back to javac + bundled JUnit.")
            self.cfg.build = "javac"
            self.backend = self._make_backend()
            self.compiler.backend = self.tester.backend = self.backend
            self.log(f"Build backend: {self.backend.name}")
            base = self.backend.compile()
        if not base.success:
            (self.out / "baseline_compile.log").write_text(base.log, encoding="utf-8")
            hint = ""
            if base.environment_error and self.backend.name == "maven":
                hint = ("\nThis looks like a Maven environment problem (e.g. plugins/dependencies cannot be "
                        "downloaded, or a JDK mismatch). For small single-module projects you can try --build javac.")
            raise FatalRunError("The ORIGINAL project does not compile with the selected backend; fix the build "
                                f"first. See {self.out / 'baseline_compile.log'}\n{base.excerpt(800)}{hint}")
        targets = self.select_classes()
        self.log(f"Target classes: {len(targets)}")
        self._emit("run_start", targets=targets, backend=self.backend.name)
        for i, q in enumerate(targets, 1):
            if self.stop_requested:
                raise FatalRunError("Stopped by the user.")
            self.log(f"[{i}/{len(targets)}] {q}")
            self._emit("class_start", index=i, total=len(targets), target_class=q)
            t0 = time.time()
            u0 = self.llm.total_usage()
            try:
                res = self.run_class(q)
            except FatalRunError:
                self._restore(q)
                raise
            except LLMError as e:
                self._restore(q)
                res = ClassResult(q, "llm_error", str(e)[:500])
                if any(code in str(e) for code in ("HTTP 401", "HTTP 403", "HTTP 404", "Cannot reach")):
                    self.results.append(res)
                    self._save_results()
                    raise FatalRunError(f"LLM endpoint problem, stopping: {e}") from e
            res.duration_s = round(time.time() - t0, 1)
            u1 = self.llm.total_usage()
            res.llm_calls = u1.calls - u0.calls
            res.prompt_tokens = u1.prompt_tokens - u0.prompt_tokens
            res.completion_tokens = u1.completion_tokens - u0.completion_tokens
            self.log(f"    -> {res.status}" + (f" ({res.reason})" if res.reason else "")
                     + (f", attempts={res.attempts}" if res.attempts else ""))
            self.results.append(res)
            self._save_results()
            self._emit("class_done", result=asdict(res))
        if self.cfg.final_check and any(r.status.startswith("accepted") for r in self.results):
            self._emit("final_check_start")
            self.final_check = self._run_full_suite()
            self._emit("final_check", result=self.final_check)
            self.log(f"Final check, whole test suite on the refactored copy: "
                     f"{'PASS' if self.final_check['success'] else 'FAIL'} "
                     f"({self.final_check['tests_run']} tests)")
        return self.results

    def _run_full_suite(self) -> dict:
        tests = sorted(t for t in self.index.test_files
                       if self.index.infos[t].kind == "class" and self.index.infos[t].methods
                       and "abstract class" not in self.index.infos[t].source)
        res = self.backend.run_tests(tests)
        out = {"success": res.success, "tests_run": res.tests_run, "test_classes": len(tests),
               "failing_tests": res.failing_tests}
        (self.out / "final_check.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
        return out

    def _save_results(self) -> None:
        with (self.out / "results.json").open("w", encoding="utf-8") as f:
            json.dump([asdict(r) for r in self.results], f, indent=2)

    def _restore(self, q: str) -> None:
        orig = getattr(self, "_originals", {}).get(q)
        if orig is not None:
            self.index.path_of(q).write_text(orig, encoding="utf-8")

    def _tests_pass_on_original(self, tests: list[str]) -> bool:
        key = tuple(tests)
        if key not in self._baseline_tests:
            res = self.backend.run_tests(tests)
            if res.environment_error:
                raise FatalRunError("Running tests failed for environment reasons:\n" + res.excerpt(2000))
            self._baseline_tests[key] = res.success
        return self._baseline_tests[key]

    def run_class(self, q: str) -> ClassResult:
        cfg = self.cfg
        path = self.index.path_of(q)
        original = path.read_text(encoding="utf-8")
        self._originals = getattr(self, "_originals", {})
        self._originals[q] = original
        info = analyze_source(original, str(path))
        m_before = class_metrics(info)
        smells = detect_smells(info)
        res = ClassResult(q, "pending", metrics_before=m_before, smells_before=smell_count(smells))

        if estimate_tokens(original) > cfg.max_class_tokens:
            res.status, res.reason = "skipped_too_large", f"> {cfg.max_class_tokens} tokens"
            return res
        tests = self.index.related_tests(q, cfg.max_related_tests)
        res.tests = tests
        if not tests and not cfg.allow_untested:
            res.status, res.reason = "skipped_no_tests", "no related tests found (use --allow-untested to override)"
            return res
        if tests and not self._tests_pass_on_original(tests):
            res.status, res.reason = "skipped_baseline_tests_fail", "related tests fail on the original code"
            return res

        context = self.index.context_sources(q, cfg.context_tokens) if cfg.use_context else []
        conv = uuid.uuid4().hex[:10]
        base_content = {"source": original, "metrics": m_before, "context": context}
        if cfg.mode == "single":
            # Single-agent baseline: no Planner, one generation, no feedback. The Generator gets the same
            # class, metrics, smells and context the Planner would have seen.
            smell_text = "; ".join(sorted({f"{s['smell']}" + (f" in {s['method']}" if s.get("method") else "")
                                           for s in smells})) or "none detected"
            res.plan = {"refactor": True, "methods": [],
                        "class_instruction": "Improve the internal quality of this class: reduce its code smells "
                                             f"and complexity without changing behaviour. Detected smells: {smell_text}."}
            current = Message("RefactoringPlan", "Controller", "RefactoringGeneratorAgent", q, 0,
                              {**base_content, "plan": res.plan}, conv)
        else:
            plan_req = Message("PlanRequest", "Controller", "PlannerAgent", q, 0,
                               {**base_content, "method_metrics": method_metrics(info), "smells": smells}, conv)
            reply = self._send(self.planner, plan_req)
            if reply.type == "NoRefactoringNeeded":
                res.status, res.reason, res.plan = "skipped_no_refactoring_needed", \
                    "planner found nothing to improve", reply.content.get("plan")
                return res
            if reply.type == "GenerationFailed":
                res.status, res.reason = "planning_failed", reply.content.get("reason", "")
                return res
            res.plan = reply.content["plan"]
            reply.content.update(base_content)  # forward the planner's message, enriched with the class context
            current = reply

        for attempt in range(cfg.budget):
            res.attempts = attempt + 1
            current.attempt_index = attempt  # feedback produced in attempt k starts attempt k+1
            gen = self._send(self.generator, current)
            if gen.type == "GenerationFailed":
                res.generation_failures += 1
                current = Message("GenerationFailed", "Controller", "RefactoringGeneratorAgent", q, attempt + 1,
                                  {"summary": gen.content.get("reason", "")}, conv)
                continue
            candidate = gen.content["source"]
            path.write_text(candidate, encoding="utf-8")
            comp = self._send(self.compiler, gen)
            if comp.type == "ToolFailure":
                self._restore(q)
                res.status, res.reason = "tool_failure", f"{comp.content.get('tool')} {comp.content.get('stage')}"
                return res
            if res.first_attempt_compiled is None:
                res.first_attempt_compiled = comp.type == "CompileSuccess"
            if comp.type == "CompileFixRequest":
                res.compile_failures += 1
                self._restore(q)
                current = comp
                continue
            comp.content.update({"tests": tests, "original": original, "source": candidate})
            tst = self._send(self.tester, comp)
            if tst.type == "ToolFailure":
                self._restore(q)
                res.status, res.reason = "tool_failure", f"{tst.content.get('tool')} {tst.content.get('stage')}"
                return res
            if tst.type == "TestFixRequest":
                res.test_failures += 1
                self._restore(q)
                current = tst
                continue
            # TestPass, or NoRelatedTests when --allow-untested is set
            res.verified_by_tests = tst.type == "TestPass"
            return self._accept(q, path, original, candidate, res)

        self._restore(q)
        self.transcript.log(Message("RejectCandidate", "Controller", "Controller", q, cfg.budget - 1,
                                    {"reason": f"{cfg.budget}-attempt budget exhausted",
                                     "action": "restore original source"}, conv))
        res.status, res.reason = "rejected", f"{cfg.budget}-attempt budget exhausted"
        return res

    def _accept(self, q: str, path: Path, original: str, candidate: str, res: ClassResult) -> ClassResult:
        info_after = analyze_source(candidate, str(path))
        res.refactorings = detect_refactorings(analyze_source(original, str(path)), info_after)
        self.index.infos[q] = info_after  # later classes see the refactored version as context
        res.metrics_after = class_metrics(info_after)
        res.smells_after = smell_count(detect_smells(info_after))
        res.smell_reduction_rate = smell_reduction_rate(res.smells_before or 0, res.smells_after)
        diff = "".join(difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                                            f"a/{path.relative_to(self.workspace)}",
                                            f"b/{path.relative_to(self.workspace)}"))
        ddir = self.out / "diffs"
        ddir.mkdir(exist_ok=True)
        dfile = ddir / f"{q}.diff"
        dfile.write_text(diff, encoding="utf-8")
        res.diff_file = str(dfile.relative_to(self.out))
        sdir = self.out / "sources"
        sdir.mkdir(exist_ok=True)
        (sdir / f"{q}.before.java").write_text(original, encoding="utf-8")
        (sdir / f"{q}.after.java").write_text(candidate, encoding="utf-8")
        res.status = "accepted" if res.verified_by_tests else "accepted_unverified"
        if self.cfg.git_commit and (self.workspace / ".git").exists():
            rel = str(path.relative_to(self.workspace))
            subprocess.run(["git", "add", rel], cwd=self.workspace, capture_output=True)
            subprocess.run(["git", "commit", "-m", f"RefAgent: refactor {q}"], cwd=self.workspace, capture_output=True)
        return res
