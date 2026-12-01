"""Build/test backends used by the Compiler and Tester agents.

MavenBackend  - for real Maven projects (`mvn compile`, `mvn test -Dtest=...`).
JavacBackend  - compiles with plain javac and runs JUnit 4 tests with JUnitCore.
                Useful for small projects, offline machines and the test suite.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

ENV_FAILURE_PATTERNS = [
    r"Could not resolve dependencies", r"Could not transfer artifact", r"Non-resolvable parent POM",
    r"Unknown host", r"Connection refused", r"command not found", r"No such file or directory",
    r"Unsupported class file major version", r"release version \d+ not supported",
    r"invalid target release", r"Could not find or load main class", r"No plugin found",
    r"PluginResolutionException", r"The JAVA_HOME environment variable is not defined",
]


@dataclass
class BuildResult:
    success: bool
    exit_code: int
    log: str
    duration_s: float
    failing_tests: list[str] = field(default_factory=list)
    tests_run: int | None = None
    environment_error: bool = False

    def excerpt(self, limit: int = 6000) -> str:
        """Most relevant part of the log for an LLM: error lines first, then the tail."""
        lines = self.log.splitlines()
        keep: list[int] = []
        for i, l in enumerate(lines):
            if re.search(r"error|ERROR|FAIL|Exception|expected|Caused by|^\d+\) ", l):
                keep.extend(range(i, min(i + 4, len(lines))))
        seen, key = set(), []
        for i in keep:
            if i not in seen:
                seen.add(i)
                key.append(lines[i])
        text = "\n".join(key[:200])
        if len(text) < limit // 2:
            text += "\n...\n" + "\n".join(lines[-80:])
        return text[:limit]


def _kill_tree(p: subprocess.Popen) -> None:
    """Kill a process and everything it started. On Windows `java` on the PATH is often a small launcher
    that starts the real JVM as a child; killing only the launcher leaves the JVM running (and the output
    pipes open), so the whole tree has to go."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=60)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        p.kill()
    except Exception:
        pass


def _run(cmd: list[str] | str, cwd: Path, timeout: int, env: dict | None = None) -> tuple[int, str, float]:
    t0 = time.time()
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    try:
        p = subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", shell=isinstance(cmd, str), env=env, **kw)
    except FileNotFoundError as e:
        return 127, f"[refagent] command not found: {e}", time.time() - t0
    try:
        stdout, stderr = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        try:
            stdout, stderr = p.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""
        out = (stdout or "") + "\n" + (stderr or "")
        return 124, out[-20000:] + f"\n[refagent] command timed out after {timeout}s and was stopped " \
                                   f"(an endless loop in the code under test?)", time.time() - t0
    except BaseException:
        _kill_tree(p)
        raise
    out = (stdout or "") + "\n" + (stderr or "")
    out = "\n".join(l for l in out.splitlines() if not l.startswith("Picked up JAVA_TOOL_OPTIONS"))
    return p.returncode, out, time.time() - t0


def _is_env_failure(log: str) -> bool:
    return any(re.search(p, log) for p in ENV_FAILURE_PATTERNS)


class BuildBackend:
    name = "base"
    test_timeout: int | None = None   # seconds for one test run; None = same as the build timeout

    def compile(self) -> BuildResult:  # pragma: no cover - interface
        raise NotImplementedError

    def run_tests(self, test_classes: list[str]) -> BuildResult:  # pragma: no cover - interface
        raise NotImplementedError


class MavenBackend(BuildBackend):
    name = "maven"

    def __init__(self, project_dir: Path, extra_args: list[str] | None = None, timeout: int = 900) -> None:
        self.dir = Path(project_dir).resolve()
        self.extra = extra_args or []
        self.timeout = timeout
        wrapper = self.dir / ("mvnw.cmd" if os.name == "nt" else "mvnw")
        self.mvn = str(wrapper) if wrapper.exists() else (shutil.which("mvn") or "mvn")

    def compile(self) -> BuildResult:
        cmd = [self.mvn, "-q", "-B", *self.extra, "compile"]
        code, log, dur = _run(cmd, self.dir, self.timeout)
        return BuildResult(code == 0, code, log, dur, environment_error=code != 0 and _is_env_failure(log)
                           and "COMPILATION ERROR" not in log)

    def run_tests(self, test_classes: list[str]) -> BuildResult:
        simple = ",".join(t.split(".")[-1] for t in test_classes)
        cmd = [self.mvn, "-B", *self.extra, "test", f"-Dtest={simple}",
               "-DfailIfNoTests=false", "-Dsurefire.failIfNoSpecifiedTests=false"]
        code, log, dur = _run(cmd, self.dir, self.test_timeout or self.timeout)
        failing = sorted(set(re.findall(r"^\[ERROR\]\s+([\w$.]+[.#][\w$]+)(?::\d+)?", log, re.M)))
        failing = [f for f in failing if not f.startswith(("Tests", "Failures", "Run"))]
        runs = re.findall(r"Tests run: (\d+), Failures: (\d+), Errors: (\d+)", log)
        tests_run = int(runs[-1][0]) if runs else None
        env = code != 0 and not failing and _is_env_failure(log) and "COMPILATION ERROR" not in log
        return BuildResult(code == 0, code, log, dur, failing, tests_run, env)


class JavacBackend(BuildBackend):
    name = "javac"

    def __init__(self, project_dir: Path, main_roots: list[Path], test_roots: list[Path],
                 classpath: list[str] | None = None, timeout: int = 600) -> None:
        self.dir = Path(project_dir).resolve()
        self.main_roots = main_roots
        self.test_roots = test_roots
        self.cp = classpath or []
        self.timeout = timeout
        self.out_main = self.dir / ".refagent-build" / "classes"
        self.out_test = self.dir / ".refagent-build" / "test-classes"

    @staticmethod
    def _java_files(roots: list[Path]) -> list[str]:
        files = []
        for r in roots:
            files += [str(p) for p in Path(r).rglob("*.java")]
        return sorted(files)

    def _javac(self, files: list[str], out: Path, cp: list[str]) -> tuple[int, str, float]:
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True, exist_ok=True)
        argfile = out.parent / f"{out.name}.args"
        argfile.write_text("\n".join(f'"{Path(f).as_posix()}"' for f in files), encoding="utf-8")
        cmd = ["javac", "-nowarn", "-encoding", "UTF-8", "-d", str(out)]
        if cp:
            cmd += ["-cp", os.pathsep.join(cp)]
        cmd.append(f"@{argfile}")
        return _run(cmd, self.dir, self.timeout)

    def compile(self) -> BuildResult:
        files = self._java_files(self.main_roots)
        code, log, dur = self._javac(files, self.out_main, self.cp)
        return BuildResult(code == 0, code, log, dur, environment_error=code == 127)

    def run_tests(self, test_classes: list[str]) -> BuildResult:
        c = self.compile()
        if not c.success:
            return c
        cp = [str(self.out_main), *self.cp]
        code, log, dur = self._javac(self._java_files(self.test_roots), self.out_test, cp)
        if code != 0:
            return BuildResult(False, code, log, dur, environment_error=code == 127)
        cmd = ["java", "-Xmx512m", "-cp", os.pathsep.join([str(self.out_test), *cp]), "org.junit.runner.JUnitCore",
               *test_classes]
        code, log2, dur2 = _run(cmd, self.dir, self.test_timeout or self.timeout)
        failing = re.findall(r"^\d+\) (\w+)\(([\w$.]+)\)", log2, re.M)
        failing = [f"{cls}#{m}" for m, cls in failing]
        m = re.search(r"Tests run: (\d+)", log2) or re.search(r"OK \((\d+) tests?\)", log2)
        env = code != 0 and not failing and _is_env_failure(log2)
        return BuildResult(code == 0, code, log2, dur + dur2, failing, int(m.group(1)) if m else None, env)


def find_junit_classpath() -> list[str]:
    """Locate junit-4 and hamcrest jars for the javac backend (env var first)."""
    env = os.environ.get("REFAGENT_JUNIT_CP")
    if env:
        return [p for p in env.split(os.pathsep) if p]
    found: dict[str, str] = {}
    bundled = Path(__file__).resolve().parent.parent / "lib"
    search = [bundled, Path.home() / ".m2" / "repository" / "junit", Path.home() / ".m2" / "repository" / "org" / "hamcrest",
              Path("/usr/share/java"), Path("/opt")]
    for base in search:
        if not base.exists():
            continue
        for p in base.rglob("*.jar"):
            n = p.name
            if re.match(r"junit-4\.\d+(\.\d+)?\.jar$", n) and "junit" not in found:
                found["junit"] = str(p)
            elif re.match(r"hamcrest-core-1\.3\.jar$", n) and "hamcrest" not in found:
                found["hamcrest"] = str(p)
        if len(found) == 2:
            break
    return list(found.values())
