"""Class-level quality metrics and a small set of code-smell detectors.

The thresholds follow the defaults used by DesigniteJava where a direct
equivalent exists, so results are comparable in spirit (not identical) to
DesigniteJava's smell counts.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

from .java_analysis import JavaClassInfo


@dataclass
class SmellThresholds:
    long_method_loc: int = 100          # Designite: Long Method
    complex_method_cc: int = 8          # Designite: Complex Method
    long_parameter_list: int = 5        # Designite: Long Parameter List
    long_statement_chars: int = 120     # Designite: Long Statement
    large_class_methods: int = 30       # Designite: Insufficient Modularization (methods)
    large_class_wmc: int = 100          # Designite: Insufficient Modularization (WMC)
    duplicate_block_lines: int = 3      # identical runs of >= N significant lines count as duplicates


def class_metrics(info: JavaClassInfo) -> dict:
    methods = info.methods
    ccs = [m.cyclomatic for m in methods] or [0]
    locs = [m.loc for m in methods] or [0]
    params = [m.param_count for m in methods] or [0]
    return {
        "LOC": info.loc,
        "NOM": len(methods),
        "NOPM": sum(1 for m in methods if m.visibility == "public"),
        "NOF": info.field_count,
        "WMC": sum(m.cyclomatic for m in methods),
        "maxCC": max(ccs),
        "avgCC": round(sum(ccs) / len(methods), 2) if methods else 0,
        "maxMethodLOC": max(locs),
        "avgMethodLOC": round(sum(locs) / len(methods), 2) if methods else 0,
        "maxParams": max(params),
    }


def method_metrics(info: JavaClassInfo) -> list[dict]:
    return [{"method": m.name, "LOC": m.loc, "CC": m.cyclomatic, "PC": m.param_count,
             "magicNumbers": m.magic_numbers, "lines": f"{m.start_line}-{m.end_line}"}
            for m in info.methods]


def detect_smells(info: JavaClassInfo, th: SmellThresholds | None = None) -> list[dict]:
    th = th or SmellThresholds()
    smells: list[dict] = []
    for m in info.methods:
        if m.loc > th.long_method_loc:
            smells.append({"smell": "Long Method", "category": "implementation", "method": m.name})
        if m.cyclomatic >= th.complex_method_cc:
            smells.append({"smell": "Complex Method", "category": "implementation", "method": m.name})
        if m.param_count >= th.long_parameter_list:
            smells.append({"smell": "Long Parameter List", "category": "implementation", "method": m.name})
        if m.long_statements:
            smells.append({"smell": "Long Statement", "category": "implementation", "method": m.name,
                           "count": m.long_statements})
        if m.magic_numbers:
            smells.append({"smell": "Magic Number", "category": "implementation", "method": m.name,
                           "count": m.magic_numbers})
    dup = duplicate_blocks(info.source, th.duplicate_block_lines)
    if dup:
        smells.append({"smell": "Duplicate Code", "category": "implementation", "method": None, "count": dup})
    wmc = sum(m.cyclomatic for m in info.methods)
    if len(info.methods) >= th.large_class_methods or wmc >= th.large_class_wmc:
        smells.append({"smell": "Insufficient Modularization", "category": "design", "method": None})
    return smells


def duplicate_blocks(source: str, window: int = 4) -> int:
    """Number of extra occurrences of identical blocks of `window` significant lines.

    Lines are normalised (comments/strings stripped, whitespace collapsed); lines that are
    only braces, imports or package declarations are ignored. Overlapping windows inside the
    same duplicated region are counted once per region.
    """
    import re
    from .java_analysis import strip_comments_and_strings
    lines = []
    for raw in strip_comments_and_strings(source).splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if line and not re.fullmatch(r"[{}();]*", line) and not line.startswith(("import ", "package ")):
            lines.append(line)
    seen: dict[tuple, int] = {}
    extra, i = 0, 0
    while i + window <= len(lines):
        key = tuple(lines[i:i + window])
        if key in seen and i >= seen[key] + window:
            extra += 1
            i += window
            continue
        seen.setdefault(key, i)
        i += 1
    return extra


def smell_count(smells: list[dict]) -> int:
    """Count smell instances (Magic Number / Long Statement count each occurrence)."""
    return sum(s.get("count", 1) for s in smells)


def _constants(source: str) -> int:
    import re
    from .java_analysis import strip_comments_and_strings
    return len(re.findall(r"\bstatic\s+final\b|\bfinal\s+static\b", strip_comments_and_strings(source)))


def detect_refactorings(before: JavaClassInfo, after: JavaClassInfo) -> dict:
    """Approximate refactoring types by comparing the class before and after.

    Extract Method: methods present after but not before (by name).
    Inline/Remove Method: non-public methods present before but not after.
    Introduce Constant: increase in static final fields.
    Change Parameters: methods (by name) whose parameter count changed.
    Simplify Method: methods (by name) whose cyclomatic complexity dropped.
    """
    b = {m.name: m for m in before.methods}
    a = {m.name: m for m in after.methods}
    common = set(a) & set(b)
    return {
        "Extract Method": len(set(a) - set(b)),
        "Inline/Remove Method": len(set(b) - set(a)),
        "Introduce Constant": max(0, _constants(after.source) - _constants(before.source)),
        "Change Parameters": sum(1 for n in common if a[n].param_count != b[n].param_count),
        "Simplify Method": sum(1 for n in common if a[n].cyclomatic < b[n].cyclomatic),
    }


def smell_reduction_rate(before: int, after: int) -> float | None:
    if before == 0:
        return None
    return round((before - after) / before * 100, 2)


def metric_deltas(before: dict, after: dict) -> dict:
    return {k: round(after[k] - before[k], 2) for k in before if k in after}


__all__ = ["SmellThresholds", "class_metrics", "method_metrics", "detect_smells", "smell_count",
           "smell_reduction_rate", "metric_deltas", "asdict"]
