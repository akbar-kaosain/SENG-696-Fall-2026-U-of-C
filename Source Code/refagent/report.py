"""Per-run summary statistics (summary.json / summary.md).

Rates are computed over the classes that were *attempted* (a refactoring was planned and at
least one candidate was generated). Smell and complexity totals are given two ways:
- over accepted classes only, and
- project level: every attempted class counts, and a rejected class keeps its original values.
The project-level numbers are the fair basis for comparing configurations.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

REFACTORING_TYPES = ["Extract Method", "Introduce Constant", "Simplify Method", "Change Parameters",
                     "Inline/Remove Method"]


def _pct(a: float, b: float) -> float | None:
    return round(100 * a / b, 1) if b else None


def _r(x: float | None, nd: int = 2) -> float | None:
    return None if x is None else round(x, nd)


def summarize(results: list, usage: dict | None = None, config: dict | None = None,
              final_check: dict | None = None, price_in: float | None = None,
              price_out: float | None = None) -> dict:
    """Aggregate ClassResult objects (or dicts with the same fields)."""
    rs = [r if isinstance(r, dict) else r.__dict__ for r in results]
    attempted = [r for r in rs if r["attempts"] > 0]
    accepted = [r for r in rs if r["status"].startswith("accepted")]
    compiled = [r for r in attempted if r["status"].startswith("accepted") or r["test_failures"] > 0]

    def after(r, key):  # project level: a rejected class keeps its original value
        if r["status"].startswith("accepted"):
            return r[key + "_after"] if key == "smells" else r["metrics_after"]
        return r[key + "_before"] if key == "smells" else r["metrics_before"]

    smells_before = sum(r["smells_before"] or 0 for r in attempted)
    smells_after = sum(after(r, "smells") or 0 for r in attempted)
    acc_before = sum(r["smells_before"] or 0 for r in accepted)
    acc_after = sum(r["smells_after"] or 0 for r in accepted)

    def avg_metric(rows, key, when):
        vals = [(r["metrics_before"] if when == "before" else after(r, "metrics"))[key] for r in rows]
        return _r(mean(vals)) if vals else None

    refactorings = Counter()
    for r in accepted:
        refactorings.update(r.get("refactorings") or {})
    calls = sum(r.get("llm_calls", 0) for r in rs)
    tin = sum(r.get("prompt_tokens", 0) for r in rs)
    tout = sum(r.get("completion_tokens", 0) for r in rs)
    cost = None
    if price_in is not None and price_out is not None:
        cost = round(tin / 1e6 * price_in + tout / 1e6 * price_out, 4)
    return {
        "classes_total": len(rs),
        "status_counts": dict(Counter(r["status"] for r in rs)),
        "classes_attempted": len(attempted),
        "classes_accepted": len(accepted),
        "acceptance_rate_pct": _pct(len(accepted), len(attempted)),
        "compile_pass_rate_pct": _pct(len(compiled), len(attempted)),
        "first_attempt_compile_rate_pct": _pct(sum(1 for r in attempted if r["first_attempt_compiled"]),
                                               len(attempted)),
        "test_pass_rate_pct": _pct(sum(1 for r in accepted if r["verified_by_tests"]), len(attempted)),
        "smells_before": smells_before,
        "smells_after": smells_after,
        "smell_reduction_pct": _pct(smells_before - smells_after, smells_before),
        "smells_before_accepted": acc_before,
        "smells_after_accepted": acc_after,
        "smell_reduction_accepted_pct": _pct(acc_before - acc_after, acc_before),
        "avg_max_cc_before": avg_metric(attempted, "maxCC", "before"),
        "avg_max_cc_after": avg_metric(attempted, "maxCC", "after"),
        "avg_wmc_before": avg_metric(attempted, "WMC", "before"),
        "avg_wmc_after": avg_metric(attempted, "WMC", "after"),
        "avg_loc_before": avg_metric(attempted, "LOC", "before"),
        "avg_loc_after": avg_metric(attempted, "LOC", "after"),
        "median_attempts_accepted": median([r["attempts"] for r in accepted]) if accepted else None,
        "mean_attempts_attempted": _r(mean([r["attempts"] for r in attempted])) if attempted else None,
        "compile_failures": sum(r["compile_failures"] for r in rs),
        "test_failures": sum(r["test_failures"] for r in rs),
        "refactorings": {k: refactorings.get(k, 0) for k in REFACTORING_TYPES},
        "llm_calls": calls,
        "prompt_tokens": tin,
        "completion_tokens": tout,
        "estimated_cost_usd": cost,
        "duration_s": round(sum(r.get("duration_s", 0) for r in rs), 1),
        "mean_duration_per_attempted_class_s": _r(mean([r["duration_s"] for r in attempted]), 1) if attempted else None,
        "final_check": final_check,
        "llm_usage": usage or {},
        "config": config or {},
    }


def _fmt(v, suffix=""):
    return "n/a" if v is None else f"{v}{suffix}"


def summary_markdown(s: dict, title: str = "RefAgent run summary") -> str:
    fc = s.get("final_check")
    fc_text = "not run" if not fc else (f"{'PASS' if fc['success'] else 'FAIL'} "
                                        f"({fc.get('tests_run')} tests in {fc.get('test_classes')} classes)")
    lines = [f"# {title}", "",
             "| Measure | Value |", "|---|---|",
             f"| Classes considered / attempted / accepted | {s['classes_total']} / {s['classes_attempted']} / "
             f"{s['classes_accepted']} |",
             f"| Acceptance rate | {_fmt(s['acceptance_rate_pct'], '%')} |",
             f"| Compile pass rate (first attempt) | {_fmt(s['compile_pass_rate_pct'], '%')} "
             f"({_fmt(s['first_attempt_compile_rate_pct'], '%')}) |",
             f"| Unit-test pass rate | {_fmt(s['test_pass_rate_pct'], '%')} |",
             f"| Code smells (project level) | {s['smells_before']} -> {s['smells_after']} "
             f"({_fmt(s['smell_reduction_pct'], '%')} reduction) |",
             f"| Avg. max cyclomatic complexity | {_fmt(s['avg_max_cc_before'])} -> {_fmt(s['avg_max_cc_after'])} |",
             f"| Median attempts (accepted classes) | {_fmt(s['median_attempts_accepted'])} |",
             f"| Compile / test failures fed back | {s['compile_failures']} / {s['test_failures']} |",
             f"| LLM calls / tokens in / tokens out | {s['llm_calls']} / {s['prompt_tokens']:,} / "
             f"{s['completion_tokens']:,} |",
             f"| Estimated cost | {_fmt(s['estimated_cost_usd'], ' USD')} |",
             f"| Time | {s['duration_s']} s |",
             f"| Whole test suite after refactoring | {fc_text} |", "",
             "Refactorings applied (accepted classes): " +
             ", ".join(f"{k} {v}" for k, v in s["refactorings"].items()), "",
             "Statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(s["status_counts"].items())), ""]
    return "\n".join(lines)


def write_reports(out: Path, results: list, usage: dict, config: dict, final_check: dict | None = None,
                  price_in: float | None = None, price_out: float | None = None) -> dict:
    s = summarize(results, usage, config, final_check, price_in, price_out)
    out = Path(out)
    (out / "summary.json").write_text(json.dumps(s, indent=2, default=str), encoding="utf-8")
    rows = ["", "## Per class", "",
            "| Class | Status | Attempts | Compile fails | Test fails | Smells | max CC | Diff |",
            "|---|---|---|---|---|---|---|---|"]
    for r in results:
        r = r if isinstance(r, dict) else r.__dict__
        mb, ma = r["metrics_before"] or {}, r["metrics_after"] or {}
        sm = f"{r['smells_before']} -> {r['smells_after']}" if r["smells_after"] is not None else f"{r['smells_before']}"
        cc = f"{mb.get('maxCC', '')} -> {ma['maxCC']}" if ma else f"{mb.get('maxCC', '')}"
        diff = f"[diff]({r['diff_file']})" if r.get("diff_file") else ""
        rows.append(f"| {r['target_class']} | {r['status']} | {r['attempts']} | {r['compile_failures']} | "
                    f"{r['test_failures']} | {sm} | {cc} | {diff} |")
    (out / "summary.md").write_text(summary_markdown(s) + "\n".join(rows) + "\n", encoding="utf-8")
    return s
