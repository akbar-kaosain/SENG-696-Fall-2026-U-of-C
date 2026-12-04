"""Stage 4: evaluation, reports, duplicate-code and refactoring detection."""
import json

from refagent.evaluate import default_classes, load_evaluation, run_evaluation, write_evaluation
from refagent.java_analysis import analyze_source
from refagent.metrics import detect_refactorings, detect_smells, duplicate_blocks
from refagent.report import summarize

from test_loop import FIX, ORDER, PLAN, ROOT, config, fenced, needs_java

BENCH = ROOT / "examples" / "benchmark"


def scripted_factory():
    from refagent.llm import ScriptedLLM
    return lambda: ScriptedLLM({
        "planner": [PLAN],
        "generator": [fenced("OrderService_bad_compile.java"), fenced("OrderService_good.java")],
        "compiler": ["ERROR SUMMARY: applyShippingFee is not declared.\nFIX: 1. Call applyShipping instead."],
        "tester": ["FAILURE SUMMARY: behaviour changed.\nFIX: revert."],
    })


def test_duplicate_detector():
    text = (BENCH / "src/main/java/com/example/bench/TextStatistics.java").read_text()
    assert duplicate_blocks(text, 3) >= 1
    assert duplicate_blocks((FIX / "OrderService_good.java").read_text(), 3) == 0
    smells = {s["smell"] for s in detect_smells(analyze_source(text))}
    assert "Duplicate Code" in smells


def test_refactoring_detector():
    before = analyze_source(ORDER.read_text())
    after = analyze_source((FIX / "OrderService_good.java").read_text())
    r = detect_refactorings(before, after)
    assert r["Extract Method"] >= 4 and r["Introduce Constant"] >= 10 and r["Simplify Method"] >= 1


def test_benchmark_has_targets():
    classes = default_classes(BENCH)
    assert len(classes) >= 10
    assert all(c.startswith("com.example.bench.") for c in classes)


def test_summarize_keeps_rejected_smells():
    rows = [{"target_class": "A", "status": "accepted", "attempts": 2, "compile_failures": 1,
             "test_failures": 0, "first_attempt_compiled": False, "verified_by_tests": True,
             "smells_before": 10, "smells_after": 2, "metrics_before": {"maxCC": 9, "WMC": 20, "LOC": 80},
             "metrics_after": {"maxCC": 4, "WMC": 18, "LOC": 90}, "refactorings": {"Extract Method": 3},
             "llm_calls": 4, "prompt_tokens": 100, "completion_tokens": 50, "duration_s": 3.0},
            {"target_class": "B", "status": "rejected", "attempts": 1, "compile_failures": 1,
             "test_failures": 0, "first_attempt_compiled": False, "verified_by_tests": False,
             "smells_before": 10, "smells_after": None, "metrics_before": {"maxCC": 7, "WMC": 10, "LOC": 40},
             "metrics_after": None, "refactorings": None,
             "llm_calls": 1, "prompt_tokens": 80, "completion_tokens": 40, "duration_s": 1.0}]
    s = summarize(rows, price_in=3.0, price_out=15.0)
    assert s["classes_accepted"] == 1 and s["acceptance_rate_pct"] == 50.0
    assert (s["smells_before"], s["smells_after"]) == (20, 12)   # B keeps its 10 smells
    assert s["smell_reduction_pct"] == 40.0
    assert s["refactorings"]["Extract Method"] == 3


@needs_java
def test_single_mode_is_one_shot_without_planner(tmp_path):
    from refagent.controller import RefactoringController
    llm = scripted_factory()()
    ctl = RefactoringController(config(tmp_path, mode="single"), llm, log=lambda *_: None)
    [res] = ctl.run()
    assert res.status == "rejected" and res.attempts == 1
    assert not any(role == "planner" for role, _ in llm.calls)


@needs_java
def test_evaluation_multi_vs_single_writes_report(tmp_path):
    ev = run_evaluation(config(tmp_path), ["multi", "single"], scripted_factory(), log=lambda *_: None)
    m, s = ev["summaries"]["multi"], ev["summaries"]["single"]
    assert m["classes_accepted"] == 1 and s["classes_accepted"] == 0
    assert m["final_check_pass"] is True
    assert m["smells_after"] < m["smells_before"] == s["smells_after"]
    out = tmp_path / "out"
    page = (out / "report.html").read_text(encoding="utf-8")
    assert "<svg" in page and "Scripted model answers" in page and "OrderService" in page
    assert "| Acceptance rate | 100.0% | 0.0% |" in (out / "evaluation.md").read_text(encoding="utf-8")
    assert json.loads((out / "multi" / "summary.json").read_text())["classes_accepted"] == 1
    # the report can be rebuilt from evaluation.json alone
    (out / "report.html").unlink()
    write_evaluation(out, load_evaluation(out))
    assert (out / "report.html").exists()


@needs_java
def test_short_class_names_fill_the_per_class_table(tmp_path):
    from dataclasses import replace
    cfg = replace(config(tmp_path), classes=["OrderService"])
    ev = run_evaluation(cfg, ["multi"], scripted_factory(), log=lambda *_: None)
    assert ev["matrix"] and ev["matrix"][0]["class"].endswith(".OrderService")
    assert ev["matrix"][0]["configs"]["multi"]["status"] == "accepted"
