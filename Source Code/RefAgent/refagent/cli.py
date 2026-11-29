"""Command-line interface.

  python -m refagent analyze <project>    metrics + code smells per class (no LLM needed)
"""
from __future__ import annotations

import argparse
import json

from .metrics import class_metrics, detect_smells, smell_count
from .project import ProjectIndex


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


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="refagent", description="Multi-agent LLM refactoring for Java projects")
    sub = p.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("analyze", help="report metrics and smells (no LLM)")
    pa.add_argument("project")
    pa.add_argument("--top", type=int, default=30)
    pa.add_argument("--json", action="store_true")
    pa.set_defaults(func=cmd_analyze)
    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
