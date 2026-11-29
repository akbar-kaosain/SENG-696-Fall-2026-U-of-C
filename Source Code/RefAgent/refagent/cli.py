"""Command-line interface.

  python -m refagent analyze   <project>                 metrics + code smells per class (no LLM)
  python -m refagent check-llm [--provider ...]           one test call to the configured model
  python -m refagent plan      <project> <Class> [...]   Planner proposes a plan; --generate also
                                                          lets the Generator write a candidate
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
import time
import uuid
from pathlib import Path

from .agents import PlannerAgent, RefactoringGeneratorAgent, plan_to_text
from .java_analysis import analyze_source, estimate_tokens
from .llm import PROVIDERS, LLMError, make_llm
from .messages import Message, Transcript
from .metrics import class_metrics, detect_smells, method_metrics, smell_count
from .project import ProjectIndex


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
    import os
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

    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
