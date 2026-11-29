"""Class-level quality metrics and a small set of code-smell detectors.

The thresholds follow the defaults used by DesigniteJava where a direct
equivalent exists, so results are comparable in spirit (not identical) to
the RefAgent paper's smell counts.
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
    wmc = sum(m.cyclomatic for m in info.methods)
    if len(info.methods) >= th.large_class_methods or wmc >= th.large_class_wmc:
        smells.append({"smell": "Insufficient Modularization", "category": "design", "method": None})
    return smells


def smell_count(smells: list[dict]) -> int:
    """Count smell instances (Magic Number / Long Statement count each occurrence)."""
    return sum(s.get("count", 1) for s in smells)


def smell_reduction_rate(before: int, after: int) -> float | None:
    if before == 0:
        return None
    return round((before - after) / before * 100, 2)


def metric_deltas(before: dict, after: dict) -> dict:
    return {k: round(after[k] - before[k], 2) for k in before if k in after}


__all__ = ["SmellThresholds", "class_metrics", "method_metrics", "detect_smells", "smell_count",
           "smell_reduction_rate", "metric_deltas", "asdict"]
