"""Evaluation: run several configurations on the same classes and compare them.

Configurations
  multi       RefAgent: Planner -> Generator -> Compiler -> Tester with the shared correction loop
  single      single-agent baseline: one generation, no Planner, no feedback (pass@1)
  no-context  RefAgent without the dependent-class context (ablation)

Outputs in the evaluation folder:
  <config>/            the normal run output (results.json, diffs/, transcript.jsonl, workspace/ ...)
  evaluation.json      all summaries and the per-class comparison
  evaluation.md        tables ready to paste into slides or a report
  report.html          one self-contained page with charts and tables (opens offline in any browser)
"""
from __future__ import annotations

import html
import json
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Callable

from .controller import FatalRunError, RefactoringController, RunConfig
from .llm import LLMClient
from .metrics import detect_smells, smell_count
from .project import ProjectIndex
from .report import REFACTORING_TYPES, summarize, write_reports

CONFIGS = {
    "multi": {"mode": "multi", "use_context": True},
    "single": {"mode": "single", "use_context": True},
    "no-context": {"mode": "multi", "use_context": False},
}
LABELS = {
    "multi": "RefAgent (4 agents)",
    "single": "Single agent (1 shot)",
    "no-context": "RefAgent, no context",
}
DESCRIPTIONS = {
    "multi": "Planner, Generator, Compiler and Tester; compile/test failures are summarised and fed back "
             "to the Generator (shared budget of attempts per class).",
    "single": "Baseline: one LLM call rewrites the class (same class, metrics, smells and context); no Planner, "
              "no feedback. The result is kept only if it compiles and the tests pass.",
    "no-context": "Ablation: the full four-agent workflow, but without the source of dependent classes.",
}


def default_classes(project: Path) -> list[str]:
    """Classes that have at least one code smell and at least one related test."""
    idx = ProjectIndex.build(project)
    out = []
    for q in sorted(idx.main_files):
        info = idx.infos[q]
        if info.kind == "class" and idx.related_tests(q) and smell_count(detect_smells(info)) > 0:
            out.append(q)
    return out


def run_evaluation(base: RunConfig, configs: list[str], llm_factory: Callable[[], LLMClient],
                   repeats: int = 1, price_in: float | None = None, price_out: float | None = None,
                   log=print) -> dict:
    out = Path(base.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    classes = base.classes or default_classes(base.project)
    if not classes:
        raise FatalRunError("No classes to evaluate (need classes with smells and related tests).")
    log(f"Evaluating {len(classes)} classes with configurations: {', '.join(configs)}"
        + (f" x {repeats} repeats" if repeats > 1 else ""))
    runs = []
    provider = model = None
    t_start = time.time()
    for rep in range(1, repeats + 1):
        for name in configs:
            run_name = name if repeats == 1 else f"{name}-r{rep}"
            log(f"\n=== {LABELS.get(name, name)}" + (f" (repeat {rep})" if repeats > 1 else "") + " ===")
            cfg = replace(base, output=out / run_name, classes=list(classes), label=name, **CONFIGS[name])
            llm = llm_factory()
            provider, model = llm.provider, llm.model
            ctl = RefactoringController(cfg, llm, log=log)
            results = ctl.run()
            usage = {role: u.as_dict() for role, u in llm.usage.items()}
            usage["total"] = llm.total_usage().as_dict()
            conf = {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(cfg).items()}
            conf.update(provider=llm.provider, model=llm.model)
            s = write_reports(cfg.output, results, usage, conf, ctl.final_check, price_in, price_out)
            runs.append({"config": name, "repeat": rep, "dir": run_name, "summary": s,
                         "results": [asdict(r) for r in results]})
    evaluation = build_evaluation(runs, classes, configs, provider, model, base, price_in, price_out,
                                  round(time.time() - t_start, 1))
    write_evaluation(out, evaluation)
    return evaluation


def build_evaluation(runs: list[dict], classes: list[str], configs: list[str], provider, model,
                     base: RunConfig, price_in, price_out, elapsed_s: float) -> dict:
    per_config = {}
    for name in configs:
        rs = [r for r in runs if r["config"] == name]
        merged = [x for r in rs for x in r["results"]]
        finals = [r["summary"].get("final_check") for r in rs if r["summary"].get("final_check")]
        s = summarize(merged, None, None, None, price_in, price_out)
        s["final_check_pass"] = (all(f["success"] for f in finals) if finals else None)
        s["repeats"] = len(rs)
        s["per_repeat"] = {k: [r["summary"][k] for r in rs] for k in
                           ("acceptance_rate_pct", "compile_pass_rate_pct", "smell_reduction_pct", "classes_accepted")}
        per_config[name] = s
    curves = attempt_curves(runs, configs, base.budget)
    # use the resolved (fully qualified) names from the results; --classes may have used short names
    seen = []
    for r in runs:
        for x in r["results"]:
            if x["target_class"] not in seen:
                seen.append(x["target_class"])
    classes = seen or classes
    matrix = []
    for q in classes:
        row = {"class": q, "configs": {}}
        for name in configs:
            entries = [x for r in runs if r["config"] == name for x in r["results"] if x["target_class"] == q]
            if not entries:
                continue
            first = entries[0]
            row["configs"][name] = {
                "status": first["status"], "attempts": first["attempts"],
                "compile_failures": first["compile_failures"], "test_failures": first["test_failures"],
                "smells_before": first["smells_before"], "smells_after": first["smells_after"],
                "max_cc_before": (first["metrics_before"] or {}).get("maxCC"),
                "max_cc_after": (first["metrics_after"] or {}).get("maxCC"),
                "diff": (f"{next(r['dir'] for r in runs if r['config'] == name)}/{first['diff_file']}"
                         if first.get("diff_file") else None),
                "accepted_runs": sum(1 for e in entries if e["status"].startswith("accepted")),
                "runs": len(entries),
            }
        matrix.append(row)
    return {
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "project": str(base.project), "provider": provider, "model": model,
        "budget": base.budget, "repeats": max(r["repeat"] for r in runs), "classes": classes,
        "configs": configs, "labels": {c: LABELS.get(c, c) for c in configs},
        "descriptions": {c: DESCRIPTIONS.get(c, "") for c in configs},
        "summaries": per_config, "matrix": matrix, "attempt_curves": curves, "runs": [{k: r[k] for k in ("config", "repeat", "dir")}
                                                            for r in runs],
        "price_in": price_in, "price_out": price_out, "elapsed_s": elapsed_s,
    }


def attempt_curves(runs: list[dict], configs: list[str], budget: int) -> dict:
    """Share of all considered classes accepted within k attempts, k = 1..budget, per configuration."""
    out = {}
    for name in configs:
        res = [x for r in runs if r["config"] == name for x in r["results"]]
        if not res:
            continue
        acc = [x["attempts"] for x in res if x["status"].startswith("accepted")]
        out[name] = [round(100 * sum(1 for a in acc if a <= k) / len(res), 1) for k in range(1, budget + 1)]
    return out


def curves_from_folder(folder: Path, ev: dict) -> dict:
    runs = []
    for r in ev.get("runs", []):
        f = Path(folder) / r["dir"] / "results.json"
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))
            runs.append({**r, "results": data if isinstance(data, list) else data.get("results", [])})
    return attempt_curves(runs, ev["configs"], ev["budget"])


def write_evaluation(out: Path, ev: dict) -> None:
    (out / "evaluation.json").write_text(json.dumps(ev, indent=2, default=str), encoding="utf-8")
    (out / "evaluation.md").write_text(evaluation_markdown(ev), encoding="utf-8")
    (out / "report.html").write_text(render_html(ev), encoding="utf-8")


def load_evaluation(folder: Path) -> dict:
    ev = json.loads((Path(folder) / "evaluation.json").read_text(encoding="utf-8"))
    if "attempt_curves" not in ev or not any(r.get("configs") for r in ev.get("matrix", [])):
        rebuilt = _rebuild_from_folder(folder, ev)
        if rebuilt:
            ev = rebuilt
    return ev


def _rebuild_from_folder(folder: Path, ev: dict) -> dict | None:
    """Recompute the comparison from the per-run results (for reports made by older versions)."""
    runs = []
    for r in ev.get("runs", []):
        f = Path(folder) / r["dir"] / "results.json"
        s = Path(folder) / r["dir"] / "summary.json"
        if not f.exists() or not s.exists():
            return None
        data = json.loads(f.read_text(encoding="utf-8"))
        runs.append({**r, "results": data if isinstance(data, list) else data.get("results", []),
                     "summary": json.loads(s.read_text(encoding="utf-8"))})
    if not runs:
        return None
    base = RunConfig(project=Path(ev["project"]), output=Path(folder), budget=ev["budget"])
    new = build_evaluation(runs, ev["classes"], ev["configs"], ev["provider"], ev["model"], base,
                           ev.get("price_in"), ev.get("price_out"), ev.get("elapsed_s", 0))
    new["generated"] = ev.get("generated", new["generated"])
    return new


# --------------------------------------------------------------------------- markdown
def _v(x, suffix=""):
    return "n/a" if x is None else f"{x}{suffix}"


def _range(s: dict, key: str) -> str:
    vals = [v for v in s.get("per_repeat", {}).get(key, []) if v is not None]
    if not vals:
        return "n/a"
    return f"{min(vals):g}% - {max(vals):g}% (runs: {', '.join(f'{v:g}' for v in vals)})"


def evaluation_markdown(ev: dict) -> str:
    cs, S, L = ev["configs"], ev["summaries"], ev["labels"]
    head = "| Measure | " + " | ".join(L[c] for c in cs) + " |"
    sep = "|---|" + "---|" * len(cs)

    def row(label, fn):
        return f"| {label} | " + " | ".join(fn(S[c]) for c in cs) + " |"

    lines = [f"# RefAgent evaluation", "",
             f"Project: `{ev['project']}` · model: {ev['provider']} / {ev['model']} · classes: {len(ev['classes'])}"
             f" · attempt budget: {ev['budget']} · repeats: {ev['repeats']} · {ev['generated']}", "",
             head, sep,
             row("Classes attempted / accepted", lambda s: f"{s['classes_attempted']} / {s['classes_accepted']}"),
             row("Acceptance rate", lambda s: _v(s["acceptance_rate_pct"], "%")),
             *([row("Acceptance per run (min-max)", lambda s: _range(s, "acceptance_rate_pct")),
                row("Smell reduction per run (min-max)", lambda s: _range(s, "smell_reduction_pct"))]
               if ev["repeats"] > 1 else []),
             row("Compile pass rate", lambda s: _v(s["compile_pass_rate_pct"], "%")),
             row("First-attempt compile rate", lambda s: _v(s["first_attempt_compile_rate_pct"], "%")),
             row("Unit-test pass rate", lambda s: _v(s["test_pass_rate_pct"], "%")),
             row("Code smells before -> after", lambda s: f"{s['smells_before']} -> {s['smells_after']}"),
             row("Smell reduction", lambda s: _v(s["smell_reduction_pct"], "%")),
             row("Avg. max complexity before -> after",
                 lambda s: f"{_v(s['avg_max_cc_before'])} -> {_v(s['avg_max_cc_after'])}"),
             row("Median attempts (accepted)", lambda s: _v(s["median_attempts_accepted"])),
             row("Whole test suite after run", lambda s: {True: "PASS", False: "FAIL", None: "n/a"}[s["final_check_pass"]]),
             row("LLM calls", lambda s: str(s["llm_calls"])),
             row("Tokens in / out", lambda s: f"{s['prompt_tokens']:,} / {s['completion_tokens']:,}"),
             row("Estimated cost", lambda s: _v(s["estimated_cost_usd"], " USD")),
             row("Time", lambda s: f"{s['duration_s']} s"), "",
             "## Refactorings applied (accepted classes)", "",
             "| Refactoring | " + " | ".join(L[c] for c in cs) + " |", sep]
    for t in REFACTORING_TYPES:
        lines.append(f"| {t} | " + " | ".join(str(S[c]["refactorings"].get(t, 0)) for c in cs) + " |")
    curves = ev.get("attempt_curves") or {}
    if curves:
        k = max(len(v) for v in curves.values())
        lines += ["", "## Accepted within k attempts (share of all classes)", "",
                  "| Configuration | " + " | ".join(f"k={i}" for i in range(1, k + 1)) + " |",
                  "|---|" + "---|" * k]
        lines += [f"| {L[c]} | " + " | ".join(f"{v:g}%" for v in curves[c]) + " |" for c in cs if c in curves]
    lines += ["", "## Per class", "", "| Class | " + " | ".join(L[c] for c in cs) + " |", sep]
    for row_ in ev["matrix"]:
        cells = []
        for c in cs:
            e = row_["configs"].get(c)
            if not e:
                cells.append("")
                continue
            sm = f"{e['smells_before']}→{e['smells_after']}" if e["smells_after"] is not None else f"{e['smells_before']}"
            cells.append(f"{e['status']} ({e['attempts']} att.), smells {sm}")
        lines.append(f"| {row_['class'].split('.')[-1]} | " + " | ".join(cells) + " |")
    lines += ["", "## Configurations", ""] + [f"- **{L[c]}**: {ev['descriptions'][c]}" for c in cs]
    if ev["provider"] == "scripted":
        lines += ["", "> Note: this evaluation used **scripted** model answers (pipeline demonstration), "
                      "not a real LLM. Do not present these numbers as model performance."]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- HTML
SERIES = ["--series-1", "--series-2", "--series-3"]


def _e(x) -> str:
    return html.escape(str(x))


def _grouped_bars(groups: list[str], series: list[str], values: list[list[float | None]], width=720,
                  max_value=100.0, unit="%", title="") -> str:
    """Vertical grouped column chart. values[g][s]; None = not available (no bar)."""
    n_s = max(1, len(series))
    left, right, top, bottom = 40, 10, 16, 44
    plot_w, plot_h = width - left - right, 220
    h = top + plot_h + bottom
    gw = plot_w / max(1, len(groups))
    bar = min(24.0, (gw * 0.7 - 2 * (n_s - 1)) / n_s)
    parts = [f'<svg class="chart" viewBox="0 0 {width} {h}" role="img" aria-label="{_e(title)}">']
    for t in range(0, 101, 25):
        v = max_value * t / 100
        y = top + plot_h - plot_h * t / 100
        parts.append(f'<line class="grid" x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="tick" x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{v:g}{unit}</text>')
    parts.append(f'<line class="axis" x1="{left}" x2="{width - right}" y1="{top + plot_h}" y2="{top + plot_h}"/>')
    for gi, g in enumerate(groups):
        cx = left + gw * gi + gw / 2
        total_w = n_s * bar + 2 * (n_s - 1)
        for si, s in enumerate(series):
            v = values[gi][si]
            x = cx - total_w / 2 + si * (bar + 2)
            if v is None:
                parts.append(f'<text class="na" x="{x + bar / 2:.1f}" y="{top + plot_h - 4}" text-anchor="middle">n/a</text>')
                continue
            bh = max(0.0, min(1.0, v / max_value)) * plot_h
            y = top + plot_h - bh
            r = min(4.0, bh / 2, bar / 2)
            path = (f"M{x:.1f},{top + plot_h} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
                    f"H{x + bar - r:.1f} Q{x + bar:.1f},{y:.1f} {x + bar:.1f},{y + r:.1f} V{top + plot_h} Z")
            parts.append(f'<g class="mark"><title>{_e(s)} · {_e(g)}: {v:g}{unit}</title>'
                         f'<rect class="hit" x="{x - 3:.1f}" y="{top}" width="{bar + 6:.1f}" height="{plot_h}"/>'
                         f'<path d="{path}" style="fill:var({SERIES[si % 3]})"/></g>')
            parts.append(f'<text class="val" x="{x + bar / 2:.1f}" y="{y - 4:.1f}" text-anchor="middle">{v:g}</text>')
        parts.append(f'<text class="cat" x="{cx:.1f}" y="{top + plot_h + 18}" text-anchor="middle">{_e(g)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _before_after_bars(rows: list[tuple[str, int, int | None]], width=720, title="") -> str:
    """Horizontal paired bars per class: before (neutral) and after (series-1)."""
    left, right, row_h, top = 190, 50, 30, 8
    plot_w = width - left - right
    h = top + row_h * len(rows) + 24
    mx = max([b for _, b, _ in rows] + [1])
    mx = ((mx + 3) // 4) * 4
    parts = [f'<svg class="chart" viewBox="0 0 {width} {h}" role="img" aria-label="{_e(title)}">']
    for t in range(0, 5):
        v = mx * t / 4
        x = left + plot_w * t / 4
        parts.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{top + row_h * len(rows)}"/>')
        parts.append(f'<text class="tick" x="{x:.1f}" y="{top + row_h * len(rows) + 16}" text-anchor="middle">{v:.0f}</text>')
    for i, (name, b, a) in enumerate(rows):
        y = top + i * row_h
        parts.append(f'<text class="cat" x="{left - 8}" y="{y + 18}" text-anchor="end">{_e(name)}</text>')
        for j, (val, cls) in enumerate(((b, "before"), (a, "after"))):
            if val is None:
                continue
            bw = plot_w * val / mx
            yy = y + 4 + j * 11
            r = min(4.0, bw / 2)
            path = (f"M{left},{yy} H{left + bw - r:.1f} Q{left + bw:.1f},{yy} {left + bw:.1f},{yy + r:.1f} "
                    f"V{yy + 10 - r:.1f} Q{left + bw:.1f},{yy + 10} {left + bw - r:.1f},{yy + 10} H{left} Z") if bw > 0 else ""
            label = "Before" if cls == "before" else "After"
            parts.append(f'<g class="mark"><title>{_e(name)} · {label}: {val} smells</title>'
                         f'<rect class="hit" x="{left}" y="{yy - 1}" width="{plot_w}" height="12"/>'
                         + (f'<path class="{cls}" d="{path}"/>' if path else "") + "</g>")
            parts.append(f'<text class="val" x="{left + bw + 5:.1f}" y="{yy + 9}">{val}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _legend(items: list[tuple[str, str]]) -> str:
    return '<div class="legend">' + "".join(
        f'<span><i style="background:var({var})"></i>{_e(label)}</span>' for label, var in items) + "</div>"


def _tile(value, label, sub="") -> str:
    return (f'<div class="tile"><div class="tv">{_e(value)}</div><div class="tl">{_e(label)}</div>'
            + (f'<div class="ts">{_e(sub)}</div>' if sub else "") + "</div>")


STATUS_TEXT = {"accepted": ("ok", "✓ accepted"), "accepted_unverified": ("warn", "! accepted (no tests)"),
               "rejected": ("bad", "✗ rejected"), "skipped_no_refactoring_needed": ("muted", "– clean"),
               "skipped_no_tests": ("muted", "– no tests"), "skipped_too_large": ("muted", "– too large"),
               "skipped_baseline_tests_fail": ("muted", "– tests fail"), "planning_failed": ("bad", "✗ plan failed"),
               "tool_failure": ("bad", "✗ tool error"), "llm_error": ("bad", "✗ LLM error")}


def render_html(ev: dict) -> str:
    cs, S, L = ev["configs"], ev["summaries"], ev["labels"]
    main = cs[0]
    m = S[main]
    series_items = [(L[c], SERIES[i % 3]) for i, c in enumerate(cs)]
    groups = ["Acceptance", "Compile pass", "1st-try compile", "Test pass", "Smell reduction"]
    keys = ["acceptance_rate_pct", "compile_pass_rate_pct", "first_attempt_compile_rate_pct", "test_pass_rate_pct",
            "smell_reduction_pct"]
    outcome = _grouped_bars(groups, [L[c] for c in cs], [[S[c][k] for c in cs] for k in keys],
                            title="Outcome by configuration")
    ref_max = max([S[c]["refactorings"].get(t, 0) for c in cs for t in REFACTORING_TYPES] + [1])
    ref_max = max(4, ((ref_max + 3) // 4) * 4)
    refs = _grouped_bars(REFACTORING_TYPES, [L[c] for c in cs],
                         [[S[c]["refactorings"].get(t, 0) for c in cs] for t in REFACTORING_TYPES],
                         max_value=ref_max, unit="", title="Refactorings applied")
    curves = ev.get("attempt_curves") or {}
    attempts_html = ""
    if curves:
        k = max(len(v) for v in curves.values())
        groups_k = [f"{i} attempt{'s' if i > 1 else ''}" for i in range(1, k + 1)]
        chart = _grouped_bars(groups_k, [L[c] for c in cs],
                              [[(curves[c][i] if c in curves and i < len(curves[c]) else None) for c in cs]
                               for i in range(k)], title="Accepted within k attempts")
        trows = "".join(f"<tr><td>{_e(L[c])}</td>" + "".join(f"<td>{v:g}%</td>" for v in curves[c]) + "</tr>"
                        for c in cs if c in curves)
        attempts_html = (f'<h2>How many attempts are needed?</h2><p class="note">Share of all classes accepted '
                         f'within k attempts. The single agent has one attempt, so its share stays flat; every '
                         f'gain after the first attempt comes from the Compiler/Tester feedback loop.</p>'
                         f'<div class="card">{_legend(series_items)}{chart}<details><summary>Table view</summary>'
                         f'<div class="scroll"><table><tr><th>Configuration</th>'
                         + "".join(f"<th>{g}</th>" for g in groups_k) + f"</tr>{trows}</table></div></details></div>")
    rows = []
    for r in ev["matrix"]:
        e = r["configs"].get(main)
        if e:
            after = e["smells_after"] if e["smells_after"] is not None else e["smells_before"]
            rows.append((r["class"].split(".")[-1], e["smells_before"], after))
    per_class_chart = _before_after_bars(rows, title="Code smells per class")

    def fc(s):
        return {True: "✓ pass", False: "✗ fail", None: "n/a"}[s["final_check_pass"]]

    def pct(x):
        return "n/a" if x is None else f"{x:g}%"

    effort_rows = "".join(
        f"<tr><td>{_e(L[c])}</td><td>{S[c]['classes_attempted']}</td><td>{S[c]['classes_accepted']}</td>"
        f"<td>{pct(S[c]['acceptance_rate_pct'])}</td><td>{S[c]['smells_before']} → {S[c]['smells_after']}</td>"
        f"<td>{pct(S[c]['smell_reduction_pct'])}</td>"
        f"<td>{_e(S[c]['avg_max_cc_before'])} → {_e(S[c]['avg_max_cc_after'])}</td>"
        f"<td>{S[c]['compile_failures']} / {S[c]['test_failures']}</td>"
        f"<td>{S[c]['llm_calls']}</td><td>{S[c]['prompt_tokens']:,} / {S[c]['completion_tokens']:,}</td>"
        f"<td>{'n/a' if S[c]['estimated_cost_usd'] is None else '$' + format(S[c]['estimated_cost_usd'], '.2f')}</td>"
        f"<td>{S[c]['duration_s']:.0f} s</td><td>{fc(S[c])}</td></tr>" for c in cs)
    outcome_rows = "".join(f"<tr><td>{_e(g)}</td>" + "".join(f"<td>{pct(S[c][k])}</td>" for c in cs) + "</tr>"
                           for g, k in zip(groups, keys))
    ref_rows = "".join(f"<tr><td>{_e(t)}</td>" + "".join(f"<td>{S[c]['refactorings'].get(t, 0)}</td>" for c in cs)
                       + "</tr>" for t in REFACTORING_TYPES)
    class_rows = []
    for r in ev["matrix"]:
        cells = []
        for c in cs:
            e = r["configs"].get(c)
            if not e:
                cells.append("<td></td>")
                continue
            cls, text = STATUS_TEXT.get(e["status"], ("muted", e["status"]))
            sm = (f"{e['smells_before']} → {e['smells_after']}" if e["smells_after"] is not None
                  else f"{e['smells_before']}")
            extra = f" · {e['accepted_runs']}/{e['runs']} runs" if e["runs"] > 1 else ""
            diff = f' · <a href="{_e(e["diff"])}">diff</a>' if e.get("diff") else ""
            cells.append(f'<td><span class="st {cls}">{text}</span><div class="sub">{e["attempts"]} attempt'
                         f'{"s" if e["attempts"] != 1 else ""} · smells {sm}{extra}{diff}</div></td>')
        class_rows.append(f"<tr><td class='cn'>{_e(r['class'].split('.')[-1])}</td>{''.join(cells)}</tr>")
    head_cells = "".join(f"<th>{_e(L[c])}</th>" for c in cs)
    repeat_note = ("" if ev["repeats"] == 1 else f" Pooled over {ev['repeats']} runs. Acceptance per run: "
                   + "; ".join(f"{_e(L[c])} {_e(_range(S[c], 'acceptance_rate_pct'))}" for c in cs) + ".")
    scripted = ev["provider"] == "scripted"
    banner = ('<div class="banner">Scripted model answers: this page demonstrates the evaluation pipeline. '
              'The numbers are not real LLM performance.</div>' if scripted else "")
    config_list = "".join(f"<li><b>{_e(L[c])}</b>: {_e(ev['descriptions'][c])}</li>" for c in cs)
    cost = m["estimated_cost_usd"]
    tiles = "".join([
        _tile(pct(m["acceptance_rate_pct"]), "classes refactored successfully",
              f"{m['classes_accepted']} of {m['classes_attempted']} attempted"
              + (f" · runs {_range(m, 'acceptance_rate_pct').split(' (')[0]}" if ev["repeats"] > 1 else "")),
        _tile(pct(m["smell_reduction_pct"]), "fewer code smells", f"{m['smells_before']} → {m['smells_after']}"),
        _tile(f"{_e(m['avg_max_cc_before'])} → {_e(m['avg_max_cc_after'])}", "avg. max complexity",
              "cyclomatic, per class"),
        _tile(fc(m), "whole test suite after refactoring", "behaviour preserved" if m["final_check_pass"] else ""),
        _tile(f"{m['duration_s'] / 60:.1f} min" + ("" if cost is None else f" · ${cost:.2f}"), "run time"
              + ("" if cost is None else " · est. cost"), f"{m['llm_calls']} LLM calls"),
    ])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RefAgent evaluation</title>
<style>
.viz-root {{ color-scheme: light; --surface-1:#ffffff; --surface-2:#f7f7f6; --text-primary:#191919; --text-secondary:#666666;
  --grid:#e7e7e7; --axis:#c2c2c2; --border:rgba(11,11,11,0.10); --series-1:#257de0; --series-2:#f47230; --series-3:#00b894;
  --before:#c2c2c2; --good:#006c10; --bad:#c62f30; --warn:#8a5a00; }}
@media (prefers-color-scheme: dark) {{ :root:where(:not([data-theme="light"])) .viz-root {{ color-scheme: dark;
  --surface-1:#191919; --surface-2:#222222; --text-primary:#efefef; --text-secondary:#9c9c9c; --grid:#303030; --axis:#474747;
  --border:rgba(255,255,255,0.10); --series-1:#338ced; --series-2:#e76624; --series-3:#00a888; --before:#5a5a5a;
  --good:#53c556; --bad:#eb6263; --warn:#f2b84b; }} }}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--surface-1); }}
.viz-root {{ background:var(--surface-1); color:var(--text-primary); font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  max-width:1040px; margin:0 auto; padding:32px 28px 60px; }}
h1 {{ font-size:28px; margin:0 0 4px; }} h2 {{ font-size:19px; margin:36px 0 6px; }}
.meta, .sub, .note, .tick, .ts {{ color:var(--text-secondary); }} .meta {{ margin:0 0 20px; }}
.banner {{ border:1px solid var(--border); border-left:4px solid var(--warn); background:var(--surface-2); padding:10px 14px; margin:0 0 20px; border-radius:6px; }}
.tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; }}
.tile {{ border:1px solid var(--border); border-radius:10px; padding:14px 16px; background:var(--surface-2); }}
.tv {{ font-size:26px; font-weight:650; font-variant-numeric:tabular-nums; }} .tl {{ font-size:13px; }} .ts {{ font-size:12px; }}
.card {{ border:1px solid var(--border); border-radius:10px; padding:16px 18px; margin-top:10px; }}
.legend {{ display:flex; gap:18px; flex-wrap:wrap; font-size:13px; margin:2px 0 8px; }}
.legend i {{ display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:6px; vertical-align:-1px; }}
svg.chart {{ width:100%; height:auto; display:block; }}
.grid {{ stroke:var(--grid); stroke-width:1; }} .axis {{ stroke:var(--axis); stroke-width:1; }}
.tick {{ font-size:11px; fill:var(--text-secondary); }} .cat {{ font-size:12px; fill:var(--text-primary); }}
.val {{ font-size:11px; fill:var(--text-primary); font-variant-numeric:tabular-nums; }} .na {{ font-size:10px; fill:var(--text-secondary); }}
.hit {{ fill:transparent; }} .mark:hover path {{ opacity:.8; }} .before {{ fill:var(--before); }} .after {{ fill:var(--series-1); }}
details {{ margin-top:8px; }} summary {{ cursor:pointer; color:var(--text-secondary); font-size:13px; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; font-variant-numeric:tabular-nums; }}
th, td {{ text-align:left; padding:7px 8px; border-bottom:1px solid var(--grid); vertical-align:top; }}
th {{ font-weight:600; border-bottom:1px solid var(--axis); }}
.cn {{ font-weight:600; }} .st {{ font-weight:600; }} .ok {{ color:var(--good); }} .bad {{ color:var(--bad); }}
.warn {{ color:var(--warn); }} .muted {{ color:var(--text-secondary); }} .sub {{ font-size:12px; color:var(--text-secondary); }}
a {{ color:var(--series-1); }} ul {{ padding-left:20px; }} .scroll {{ overflow-x:auto; }}
</style></head>
<body><div class="viz-root">
<h1>RefAgent evaluation</h1>
<p class="meta">{_e(Path(ev['project']).name)} · {len(ev['classes'])} classes · model {_e(ev['provider'])} / {_e(ev['model'])}
 · up to {ev['budget']} attempts per class{'' if ev['repeats'] == 1 else f" · {ev['repeats']} repeats"} · {_e(ev['generated'])}</p>
{banner}
<h2>Headline: {_e(L[main])}</h2>
<div class="tiles">{tiles}</div>

<h2>Outcome by configuration</h2>
<p class="note">Share of attempted classes. Smell reduction counts every attempted class; a rejected class keeps its original smells.{repeat_note}</p>
<div class="card">{_legend(series_items)}{outcome}
<details><summary>Table view</summary><div class="scroll"><table><tr><th>Measure</th>{head_cells}</tr>{outcome_rows}</table></div></details></div>

{attempts_html}

<h2>Code smells per class: {_e(L[main])}</h2>
<div class="card">{_legend([("Before", "--before"), ("After", "--series-1")])}{per_class_chart}</div>

<h2>Refactorings applied</h2>
<p class="note">Detected by comparing each accepted class before and after.</p>
<div class="card">{_legend(series_items)}{refs}
<details><summary>Table view</summary><div class="scroll"><table><tr><th>Refactoring</th>{head_cells}</tr>{ref_rows}</table></div></details></div>

<h2>Results and effort</h2>
<div class="card scroll"><table><tr><th>Configuration</th><th>Attempted</th><th>Accepted</th><th>Rate</th><th>Smells</th>
<th>Reduction</th><th>Avg. max CC</th><th>Compile / test fails</th><th>LLM calls</th><th>Tokens in / out</th><th>Cost</th><th>Time</th><th>Test suite</th></tr>
{effort_rows}</table></div>

<h2>Per class</h2>
<div class="card scroll"><table><tr><th>Class</th>{head_cells}</tr>{''.join(class_rows)}</table></div>

<h2>Method</h2>
<ul>{config_list}
<li>A refactoring is <b>accepted</b> only if the project compiles and every related JUnit test still passes; otherwise the original class is restored.</li>
<li>Code smells (Complex Method, Long Parameter List, Magic Number, Long Statement, Duplicate Code, Insufficient Modularization) use DesigniteJava-style thresholds.</li>
<li>After each run, the whole test suite is run once more on the refactored copy of the project.</li></ul>
</div></body></html>
"""
