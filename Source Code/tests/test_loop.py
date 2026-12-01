"""End-to-end tests of the correction loop with a scripted LLM, real javac and real JUnit."""
import json
import os
import shutil
from pathlib import Path

import pytest

from refagent.build import find_junit_classpath
from refagent.controller import RefactoringController, RunConfig

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "examples" / "shop"
ORDER = SHOP / "src/main/java/com/example/shop/OrderService.java"
FIX = Path(__file__).parent / "fixtures"
JUNIT = find_junit_classpath()
needs_java = pytest.mark.skipif(len(JUNIT) < 2 or not shutil.which("javac"),
                                reason="javac and JUnit 4 + hamcrest jars are required")

PLAN = json.dumps({"refactor": True, "class_instruction": "Replace magic numbers with named constants.",
                   "methods": [{"name": "computeTotal", "refactor": True,
                                "instruction": "Extract lineTotal, applyLoyaltyDiscount, applyTax, applyShipping."}]})


def fenced(name: str) -> str:
    return "Here is the refactored class:\n```java\n" + (FIX / name).read_text() + "```\n"


def config(tmp_path, **kw):
    kw.setdefault("classes", ["OrderService"])
    return RunConfig(project=SHOP, output=tmp_path / "out", build="javac", classpath=JUNIT, **kw)


def test_bundled_junit_is_found():
    names = sorted(Path(p).name for p in JUNIT)
    assert names == ["hamcrest-core-1.3.jar", "junit-4.13.2.jar"]


@needs_java
def test_compile_fix_then_test_fix_then_accept(tmp_path):
    from refagent.llm import ScriptedLLM
    llm = ScriptedLLM({
        "planner": [PLAN],
        "generator": [fenced("OrderService_bad_compile.java"), fenced("OrderService_bad_behaviour.java"),
                      fenced("OrderService_good.java")],
        "compiler": ["ERROR SUMMARY: applyShippingFee is not declared.\nFIX: 1. Call applyShipping instead."],
        "tester": ["FAILURE SUMMARY: new members lost the 3% discount.\nFIX: 1. Restore NEW_MEMBER_DISCOUNT."],
    })
    ctl = RefactoringController(config(tmp_path), llm, log=lambda *_: None)
    [res] = ctl.run()
    assert res.status == "accepted", res
    assert (res.attempts, res.compile_failures, res.test_failures) == (3, 1, 1)
    assert res.first_attempt_compiled is False and res.verified_by_tests
    assert res.smells_after < res.smells_before
    ws_src = (ctl.workspace / "src/main/java/com/example/shop/OrderService.java").read_text()
    assert "applyLoyaltyDiscount" in ws_src
    assert "applyLoyaltyDiscount" not in ORDER.read_text()  # the original project is never touched
    gen_calls = [m for role, m in llm.calls if role == "generator"]
    assert "applyShippingFee is not declared" in gen_calls[1][-1]["content"]
    assert "lost the 3% discount" in gen_calls[2][-1]["content"]
    types = [json.loads(l)["type"] for l in (tmp_path / "out/transcript.jsonl").read_text().splitlines()]
    assert types == ["PlanRequest", "RefactoringPlan", "RefactoredCodeReady", "CompileFixRequest",
                     "RefactoredCodeReady", "CompileSuccess", "TestFixRequest", "RefactoredCodeReady",
                     "CompileSuccess", "TestPass"]
    assert (tmp_path / "out/diffs/com.example.shop.OrderService.diff").read_text().startswith("---")


@needs_java
def test_budget_exhausted_restores_original(tmp_path):
    from refagent.llm import ScriptedLLM
    llm = ScriptedLLM({"planner": [PLAN], "generator": [fenced("OrderService_bad_behaviour.java")],
                       "tester": ["FAILURE SUMMARY: behaviour changed.\nFIX: revert."]})
    ctl = RefactoringController(config(tmp_path, budget=3), llm, log=lambda *_: None)
    [res] = ctl.run()
    assert res.status == "rejected" and res.attempts == 3 and res.test_failures == 3
    assert (ctl.workspace / "src/main/java/com/example/shop/OrderService.java").read_text() == ORDER.read_text()
    last = json.loads((tmp_path / "out/transcript.jsonl").read_text().splitlines()[-1])
    assert last["type"] == "RejectCandidate" and last["performative"] == "failure"


@needs_java
def test_invalid_generation_is_fed_back_without_compiling(tmp_path):
    from refagent.llm import ScriptedLLM
    llm = ScriptedLLM({"planner": [PLAN], "generator": ["no code, sorry", "still nothing",
                                                         fenced("OrderService_good.java")]})
    [res] = RefactoringController(config(tmp_path, budget=4), llm, log=lambda *_: None).run()
    assert res.status == "accepted" and res.generation_failures == 1 and res.attempts == 2


@needs_java
def test_clean_class_and_untested_class_are_skipped(tmp_path):
    from refagent.llm import ScriptedLLM
    llm = ScriptedLLM({"planner": ['{"refactor": false, "class_instruction": "", "methods": []}']})
    results = RefactoringController(config(tmp_path, classes=["InventoryManager"]), llm,
                                    log=lambda *_: None).run()
    assert [r.status for r in results] == ["skipped_no_refactoring_needed"]


@needs_java
def test_demo_script_accepts_both_classes(tmp_path):
    from refagent.cli import main
    code = main(["run", str(SHOP), "--classes", "OrderService", "InventoryManager", "--build", "javac",
                 "--provider", "scripted", "--script", str(ROOT / "examples/demo_script.json"),
                 "-o", str(tmp_path / "demo")])
    assert code == 0
    results = json.loads((tmp_path / "demo/results.json").read_text())
    assert [r["status"] for r in results] == ["accepted", "accepted"]
    assert [r["attempts"] for r in results] == [3, 1]


@needs_java
def test_relative_output_dir(tmp_path, monkeypatch):
    from refagent.cli import main
    monkeypatch.chdir(tmp_path)
    code = main(["run", str(SHOP), "--classes", "OrderService", "--build", "javac", "--provider", "scripted",
                 "--script", str(ROOT / "examples/demo_script.json"), "-o", "rel-out"])
    assert code == 0 and (tmp_path / "rel-out/diffs/com.example.shop.OrderService.diff").exists()


def test_auto_build_uses_javac_without_maven(tmp_path, monkeypatch):
    import refagent.controller as c
    from refagent.llm import ScriptedLLM
    monkeypatch.setattr(c.shutil, "which", lambda name: None)
    cfg = RunConfig(project=SHOP, output=tmp_path / "out", build="auto")
    ctl = RefactoringController(cfg, ScriptedLLM({}), log=lambda *_: None)
    assert ctl.backend.name == "javac"


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell script as a fake mvn")
def test_maven_backend_commands_and_surefire_parsing(tmp_path, monkeypatch):
    from refagent.build import MavenBackend
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "mvn"
    fake.write_text("""#!/bin/sh
echo "$@" >> "$MVN_LOG"
case "$*" in
  *test*) echo "[ERROR] Tests run: 6, Failures: 1, Errors: 0, Skipped: 0"
          echo "[ERROR]   OrderServiceTest.bulkFoodAndLoyalMember:24 expected:<90.04> but was:<89.0>"
          exit 1;;
  *) exit 0;;
esac
""")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}" + os.environ["PATH"])
    monkeypatch.setenv("MVN_LOG", str(tmp_path / "mvn.log"))
    proj = tmp_path / "p"
    proj.mkdir()
    b = MavenBackend(proj, ["-o"])
    assert b.compile().success
    r = b.run_tests(["com.example.shop.OrderServiceTest"])
    assert not r.success and r.failing_tests == ["OrderServiceTest.bulkFoodAndLoyalMember"]
    assert r.tests_run == 6 and not r.environment_error
    calls = (tmp_path / "mvn.log").read_text().splitlines()
    assert calls[0] == "-q -B -o compile"
    assert "-Dtest=OrderServiceTest" in calls[1]


@needs_java
def test_endless_loop_candidate_is_stopped(tmp_path):
    """A candidate that never terminates must time out, fail and be retried, not hang the run."""
    from refagent.llm import ScriptedLLM
    good = (FIX / "OrderService_good.java").read_text()
    looping = good.replace("public double computeTotal(", "public double computeTotal(", 1)
    i = looping.index("{", looping.index("public double computeTotal(")) + 1
    looping = looping[:i] + "\n        while (System.nanoTime() > 0) { }\n" + looping[i:]
    llm = ScriptedLLM({"planner": [PLAN],
                       "generator": ["```java\n" + looping + "```", fenced("OrderService_good.java")],
                       "tester": ["FAILURE SUMMARY: the tests timed out (endless loop).\nFIX: remove the loop."]})
    ctl = RefactoringController(config(tmp_path, test_timeout=8), llm, log=lambda *_: None)
    [res] = ctl.run()
    assert res.status == "accepted" and res.attempts == 2 and res.test_failures == 1
