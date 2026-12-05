"""Command-line interface.

  python -m refagent analyze   <project>                 metrics + code smells per class (no LLM)
  python -m refagent check-llm [--provider ...]           one test call to the configured model
  python -m refagent plan      <project> <Class> [...]   Planner proposes a plan; --generate also
                                                          lets the Generator write a candidate
  python -m refagent run       <project> [...]           full multi-agent refactoring: plan, generate,
                                                          compile, test, correct (shared 20-attempt budget)
  python -m refagent evaluate  <project> [...]           run several configurations (4 agents, single agent,
                                                          no context) on the same classes; writes report.html
  python -m refagent report    <eval-folder>             rebuild report.html / evaluation.md from evaluation.json
  python -m refagent ui        [--port 8765]             web UI: run the agents live and see what each contributed
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
import time
import uuid
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .agents import PlannerAgent, RefactoringGeneratorAgent, plan_to_text
from .controller import FatalRunError, RefactoringController, RunConfig
from .evaluate import CONFIGS, load_evaluation, run_evaluation, write_evaluation
from .java_analysis import analyze_source, estimate_tokens
from .llm import PROVIDERS, LLMError, make_llm
from .messages import Message, Transcript
from .metrics import class_metrics, detect_smells, method_metrics, smell_count
from .project import ProjectIndex
from .report import write_reports


# ------------------------------------------------------------------ LLM options
def add_llm_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("LLM")
    g.add_argument("--provider", choices=PROVIDERS, default="anthropic",
                   help="anthropic (Claude, default), openai, ollama (local), scripted (replay a JSON file)")
    g.add_argument("--model", help="model name (default depends on provider, e.g. claude-sonnet-5-5)")
    g.add_argument("--base-url", help="override the endpoint URL (e.g. http://localhost:11434/v1 for Ollama)")
    g.add_argument("--api-key-env", help="name of the environment variable that holds the API key "
                                         "(default: ANTHROPIC_API_KEY for Claude, OPENAI_API_KEY for OpenAI)")
    g.add_argument("--temperature", type=float, help="sampling temperature (not sent to Claude unless given)")
    g.add_argument("--max-output-tokens", type=int, help="max tokens per reply")
    g.add_argument("--script", help="JSON file with scripted responses per role (for --provider scripted)")


def llm_from_args(a):
    script = json.loads(Path(a.script).read_text(encoding="utf-8")) if a.script else None
    key = os.environ.get(a.api_key_env, "") if a.api_key_env else None
    return make_llm(a.provider, model=a.model, api_key=key, base_url=a.base_url, temperature=a.temperature,
                    max_tokens=a.max_output_tokens, script=script)


# ------------------------------------------------------------------ commands
def cmd_analyze(a) -> int:
    idx = ProjectIndex.build(a.project)
    rows = []
    for q in sorted(idx.main_files):
        info = idx.infos[q]
        if info.kind not in ("class", "enum"):
            continue
        m = class_metrics(info)
        sm = detect_smells(info)
        rows.append({"class": q, "smells": smell_count(sm), "tests": len(idx.related_tests(q)), **m,
                     "smell_list": sorted({s["smell"] for s in sm})})
    rows.sort(key=lambda r: (-r["smells"], -r["WMC"]))
    if a.json:
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'class':55} {'smells':>6} {'tests':>5} {'LOC':>5} {'NOM':>4} {'WMC':>4} {'maxCC':>5}  smell types")
    for r in rows[: a.top]:
        print(f"{r['class'][:55]:55} {r['smells']:>6} {r['tests']:>5} {r['LOC']:>5} {r['NOM']:>4} {r['WMC']:>4} "
              f"{r['maxCC']:>5}  {', '.join(r['smell_list'])}")
    print(f"\n{len(rows)} classes, {sum(r['smells'] for r in rows)} smell instances, "
          f"{sum(1 for r in rows if r['tests'])} classes with related tests")
    return 0


def cmd_check_llm(a) -> int:
    try:
        llm = llm_from_args(a)
        t0 = time.time()
        text = llm.chat([{"role": "user", "content": "Reply with the single word: ready"}], role="check")
        print(f"OK ({llm.provider}, {llm.model}) in {time.time() - t0:.1f}s: {text.strip()[:80]!r}")
        return 0
    except LLMError as e:
        print(f"LLM check failed: {e}", file=sys.stderr)
        return 2


def cmd_plan(a) -> int:
    idx = ProjectIndex.build(a.project)
    q = idx.resolve(a.target)
    if q is None:
        print(f"Class '{a.target}' not found (or ambiguous) in {a.project}", file=sys.stderr)
        return 2
    path = idx.path_of(q)
    source = path.read_text(encoding="utf-8")
    info = analyze_source(source, str(path))
    if estimate_tokens(source) > a.max_class_tokens:
        print(f"{q} is larger than {a.max_class_tokens} tokens; skipped.", file=sys.stderr)
        return 2
    out = Path(a.output or f"refagent-out/plan-{info.name}-{time.strftime('%Y%m%d-%H%M%S')}").resolve()
    out.mkdir(parents=True, exist_ok=True)
    transcript = Transcript(out / "transcript.jsonl")
    llm = llm_from_args(a)
    metrics = class_metrics(info)
    smells = detect_smells(info)
    context = idx.context_sources(q, a.context_tokens)
    conv = uuid.uuid4().hex[:10]
    base = {"source": source, "metrics": metrics, "context": context}

    print(f"Target: {q}  (smells: {smell_count(smells)}, maxCC: {metrics['maxCC']}, "
          f"context classes: {len(context)})")
    req = transcript.log(Message("PlanRequest", "Controller", "PlannerAgent", q, 0,
                                 {**base, "method_metrics": method_metrics(info), "smells": smells}, conv))
    try:
        reply = transcript.log(PlannerAgent(llm).handle(req))
        print(f"\nPlannerAgent -> {reply.receiver}: {reply.type} ({reply.performative})")
        if reply.type != "RefactoringPlan":
            print(json.dumps(reply.content, indent=2)[:2000])
            return 0
        print(plan_to_text(reply.content["plan"]))
        (out / "plan.json").write_text(json.dumps(reply.content["plan"], indent=2), encoding="utf-8")
        if a.generate:
            reply.content.update(base)
            gen = transcript.log(RefactoringGeneratorAgent(llm).handle(reply))
            print(f"\nRefactoringGeneratorAgent -> {gen.receiver}: {gen.type} ({gen.performative})")
            if gen.type == "RefactoredCodeReady":
                cand = gen.content["source"]
                (out / f"{info.name}.candidate.java").write_text(cand, encoding="utf-8")
                diff = "".join(difflib.unified_diff(source.splitlines(True), cand.splitlines(True),
                                                    f"a/{info.name}.java", f"b/{info.name}.java"))
                (out / f"{info.name}.diff").write_text(diff, encoding="utf-8")
                after = analyze_source(cand)
                print(f"Candidate written (not yet compiled or tested): smells {smell_count(smells)} -> "
                      f"{smell_count(detect_smells(after))}, maxCC {metrics['maxCC']} -> "
                      f"{class_metrics(after)['maxCC']}")
            else:
                print(gen.content.get("reason", ""))
    except LLMError as e:
        print(f"LLM error: {e}", file=sys.stderr)
        return 3
    usage = llm.total_usage().as_dict()
    print(f"\nLLM usage: {usage}\nOutput: {out}")
    return 0


def config_from_args(a, out: Path) -> RunConfig:
    return RunConfig(project=Path(a.project), output=out, build=a.build,
                     classpath=[p for p in (a.classpath or "").split(os.pathsep) if p],
                     maven_args=a.maven_args.split() if a.maven_args else [], budget=a.budget,
                     max_class_tokens=a.max_class_tokens, context_tokens=a.context_tokens,
                     max_related_tests=a.max_related_tests, classes=a.classes or [], max_classes=a.max_classes,
                     sample=a.sample, seed=a.seed, allow_untested=a.allow_untested,
                     summarize_failures=not a.no_summaries, in_place=getattr(a, "in_place", False),
                     git_commit=getattr(a, "git_commit", False), timeout=a.timeout,
                     test_timeout=a.test_timeout,
                     mode=getattr(a, "mode", "multi"), use_context=not getattr(a, "no_context", False))


def cmd_run(a) -> int:
    out = Path(a.output or f"refagent-out/{Path(a.project).resolve().name}-{time.strftime('%Y%m%d-%H%M%S')}")
    cfg = config_from_args(a, out)
    try:
        llm = llm_from_args(a)
    except LLMError as e:
        print(f"LLM setup failed: {e}", file=sys.stderr)
        return 2
    t0 = time.time()
    code = 0
    ctl = None
    try:
        ctl = RefactoringController(cfg, llm)
        results = ctl.run()
    except FatalRunError as e:
        print(f"\nStopped: {e}", file=sys.stderr)
        results = ctl.results if ctl else []
        code = 3
    statuses = Counter(r.status for r in results)
    attempted = [r for r in results if r.attempts]
    accepted = [r for r in results if r.status.startswith("accepted")]
    print(f"\nDone in {time.time() - t0:.0f}s with {llm.provider} / {llm.model}.")
    print(f"Classes: {len(results)} considered, {len(attempted)} attempted, {len(accepted)} accepted")
    print("Statuses: " + ", ".join(f"{k}={v}" for k, v in sorted(statuses.items())))
    for r in accepted:
        print(f"  {r.target_class}: smells {r.smells_before} -> {r.smells_after}, "
              f"maxCC {r.metrics_before['maxCC']} -> {r.metrics_after['maxCC']}, attempts {r.attempts}")
    usage = {role: u.as_dict() for role, u in llm.usage.items()}
    usage["total"] = llm.total_usage().as_dict()
    print(f"LLM usage: {usage['total']}")
    out = Path(cfg.output).resolve()
    conf = {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(cfg).items()}
    conf.update(provider=llm.provider, model=llm.model)
    if results:
        write_reports(out, results, usage, conf, getattr(ctl, "final_check", None), a.price_in, a.price_out)
    print(f"Results: {out / 'summary.md'}  (results.json, diffs/, transcript.jsonl in {out})")
    return code


def cmd_evaluate(a) -> int:
    out = Path(a.output or f"refagent-eval/{Path(a.project).resolve().name}-{time.strftime('%Y%m%d-%H%M%S')}")
    cfg = config_from_args(a, out)
    try:
        llm_from_args(a)  # fail early on a missing key
    except LLMError as e:
        print(f"LLM setup failed: {e}", file=sys.stderr)
        return 2
    try:
        ev = run_evaluation(cfg, a.configs, lambda: llm_from_args(a), repeats=a.repeats,
                            price_in=a.price_in, price_out=a.price_out)
    except FatalRunError as e:
        print(f"\nStopped: {e}", file=sys.stderr)
        return 3
    out = out.resolve()
    print("\n" + "=" * 70)
    for c in ev["configs"]:
        s = ev["summaries"][c]
        print(f"{ev['labels'][c]:26} accepted {s['classes_accepted']}/{s['classes_attempted']}"
              f" ({s['acceptance_rate_pct']}%), smells {s['smells_before']} -> {s['smells_after']}"
              f" ({s['smell_reduction_pct']}%), LLM calls {s['llm_calls']}, {s['duration_s']:.0f}s")
    print(f"\nReport:  {out / 'report.html'}   (open it in a browser)")
    print(f"Tables:  {out / 'evaluation.md'}")
    return 0


def cmd_report(a) -> int:
    folder = Path(a.folder)
    if not (folder / "evaluation.json").exists():
        print(f"No evaluation.json in {folder}", file=sys.stderr)
        return 2
    write_evaluation(folder, load_evaluation(folder))
    print(f"Rebuilt {folder.resolve() / 'report.html'} and evaluation.md")
    return 0


def cmd_ui(a) -> int:
    from .ui import serve
    root = Path(a.root).resolve() if a.root else Path(__file__).resolve().parent.parent
    serve(root, host=a.host, port=a.port, open_browser=not a.no_browser)
    return 0


def add_run_args(pr: argparse.ArgumentParser) -> None:
    pr.add_argument("--classes", nargs="*", help="only these classes (simple or qualified names, or file paths)")
    pr.add_argument("--max-classes", type=int)
    pr.add_argument("--sample", type=int, help="random sample of N classes (seeded)")
    pr.add_argument("--seed", type=int, default=7)
    pr.add_argument("--budget", type=int, default=20, help="attempts per class shared by compile+test (default 20)")
    pr.add_argument("--max-class-tokens", type=int, default=4096)
    pr.add_argument("--context-tokens", type=int, default=6000)
    pr.add_argument("--max-related-tests", type=int, default=25,
                    help="cap on related test classes run per attempt (FooTest first, then smallest)")
    pr.add_argument("--build", choices=["auto", "maven", "javac"], default="auto",
                    help="auto = Maven if a pom.xml exists and Maven is installed, otherwise javac + JUnit")
    pr.add_argument("--maven-args", help='extra Maven args, e.g. "-o -pl core"')
    pr.add_argument("--classpath", help="extra jars for the javac backend (JUnit 4 + hamcrest are bundled in lib/)")
    pr.add_argument("--allow-untested", action="store_true",
                    help="also refactor classes without related tests (reported as accepted_unverified)")
    pr.add_argument("--no-summaries", action="store_true", help="send raw logs instead of LLM failure summaries")
    pr.add_argument("--timeout", type=int, default=900, help="seconds per build command")
    pr.add_argument("--test-timeout", type=int, default=180,
                    help="seconds per test run; a candidate with an endless loop is stopped and fails (default 180)")
    pr.add_argument("--price-in", type=float, help="USD per million input tokens (for the cost estimate)")
    pr.add_argument("--price-out", type=float, help="USD per million output tokens (for the cost estimate)")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="refagent", description="Multi-agent LLM refactoring for Java projects")
    sub = p.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("analyze", help="report metrics and smells (no LLM)")
    pa.add_argument("project")
    pa.add_argument("--top", type=int, default=30)
    pa.add_argument("--json", action="store_true")
    pa.set_defaults(func=cmd_analyze)

    pc = sub.add_parser("check-llm", help="send one test request to the configured model")
    add_llm_args(pc)
    pc.set_defaults(func=cmd_check_llm)

    pp = sub.add_parser("plan", help="let the Planner (and optionally the Generator) work on one class")
    pp.add_argument("project")
    pp.add_argument("target", help="class name (simple or qualified) or file path")
    pp.add_argument("--generate", action="store_true", help="also let the Generator write a candidate")
    pp.add_argument("-o", "--output", help="output folder (default refagent-out/plan-<Class>-<time>)")
    pp.add_argument("--max-class-tokens", type=int, default=4096)
    pp.add_argument("--context-tokens", type=int, default=6000)
    add_llm_args(pp)
    pp.set_defaults(func=cmd_plan)

    pr = sub.add_parser("run", help="refactor classes with the full multi-agent workflow")
    pr.add_argument("project", help="path to the Java project (a copy is refactored unless --in-place)")
    pr.add_argument("-o", "--output", help="output folder (default refagent-out/<project>-<time>)")
    add_run_args(pr)
    pr.add_argument("--mode", choices=["multi", "single"], default="multi",
                    help="multi = four agents with feedback loop; single = one-shot single-agent baseline")
    pr.add_argument("--no-context", action="store_true", help="do not send dependent classes to the agents")
    pr.add_argument("--in-place", action="store_true", help="modify the project directly (default: work on a copy)")
    pr.add_argument("--git-commit", action="store_true", help="commit each accepted class in the workspace repo")
    add_llm_args(pr)
    pr.set_defaults(func=cmd_run)

    pe = sub.add_parser("evaluate", help="compare configurations on the same classes and write report.html")
    pe.add_argument("project", help="path to the Java project (never modified; each run works on a copy)")
    pe.add_argument("-o", "--output", help="output folder (default refagent-eval/<project>-<time>)")
    pe.add_argument("--configs", nargs="+", choices=list(CONFIGS), default=["multi", "single"],
                    help="configurations to compare (default: multi single; add no-context for the ablation)")
    pe.add_argument("--repeats", type=int, default=1, help="run every configuration N times (default 1)")
    add_run_args(pe)
    add_llm_args(pe)
    pe.set_defaults(func=cmd_evaluate)

    pq = sub.add_parser("report", help="rebuild report.html and evaluation.md from an evaluation folder")
    pq.add_argument("folder")
    pq.set_defaults(func=cmd_report)

    pu = sub.add_parser("ui", help="open the web UI (runs locally, in your browser)")
    pu.add_argument("--port", type=int, default=8765)
    pu.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    pu.add_argument("--root", help="folder with examples/ and refagent-eval/ (default: the Source Code folder)")
    pu.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    pu.set_defaults(func=cmd_ui)

    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
