# RefAgent: multi-agent LLM refactoring for Java

| | |
|---|---|
| **Student** | Mohammad Kaosain Akbar |
| **Student ID** | 30136155 |
| **Course** | SENG 696: Agent-Based Software Engineering |
| **Instructor** | Dr. Behrouz Far |
| **Semester** | Fall 2026 |
| **Institution** | Schulich School of Engineering, University of Calgary |
| **Video presentation** | [Google Drive folder](https://drive.google.com/drive/folders/1Wu2XFJqSKiTv6xPf3kYBh_fajZ75JVrh?usp=sharing) |

RefAgent is a multi-agent system that uses large language models to refactor Java code automatically.
Four agents (Planner, Generator, Compiler, Tester) work through a Java project class by class. A change
is kept only if the project still compiles and the related tests still pass.

## Repository contents

| Folder | Contents |
|---|---|
| [`Reports/`](Reports) | Report 1 (MaSE requirements and design) and Report 2 (detailed development document) |
| [`Presentation/`](Presentation) | Final presentation slides (PDF and PowerPoint); the recorded video presentation is in the [Google Drive folder](https://drive.google.com/drive/folders/1Wu2XFJqSKiTv6xPf3kYBh_fajZ75JVrh?usp=sharing) |
| [`Source Code/`](Source%20Code) | Python implementation, web UI, sample Java projects, benchmark and tests |

## Results

Evaluated on the 11-class benchmark (153 code smells, 47 JUnit tests), comparing the four-agent system
(up to 5 attempts per class, with Compiler/Tester feedback) with a single-agent baseline (one model call,
no plan, no feedback). Three runs per model. A class counts as accepted only if it compiles and all its
related tests pass; otherwise the original is restored.

| Model | Accepted: 4 agents | Accepted: single agent | Smells removed: 4 agents / single |
|---|---|---|---|
| qwen2.5-coder 7B (local, Ollama) | 78.1% | 60.6% | 27.1% / 20.5% |
| Claude Haiku 5.5 | 100% | 97.0% | 97.4% / 92.6% |
| Claude Sonnet 5.5 | 100% | 100% | 98.9% / 96.5% |

Acceptance is the share of attempted classes, pooled over the three runs. The whole test suite passed after
every run. The feedback loop helps most with the weaker model: with qwen 7B, both setups accept about the
same share on the first attempt (58% vs 61%), and the gain comes from attempts 2 and 3.

## Status: stage 5 (web UI)

- [x] Dependency-free Java source scanner (types, methods, fields, references)
- [x] Class and method metrics (LOC, NOM, NOF, WMC, cyclomatic complexity, parameters)
- [x] Code-smell detection with DesigniteJava-style thresholds
- [x] Project index: first-degree dependencies and related test classes
- [x] `analyze` command
- [x] LLM clients: Claude (native Messages API), OpenAI-compatible endpoints, local Ollama
- [x] Typed agent messages with FIPA-ACL performatives and a message transcript
- [x] Planner agent (JSON refactoring plan) and Generator agent (refactored class, validated before it is passed on)
- [x] `check-llm` and `plan` commands
- [x] Compiler agent (Maven or javac) and Tester agent (JUnit), each summarising failures for the Generator
- [x] Controller with the shared 20-attempt correction loop; the original class is restored on failure
- [x] `run` command: works on a copy of the project, writes results, diffs and the message transcript
- [x] Benchmark project: 11 smelly Java classes with 47 JUnit tests (`examples/benchmark`)
- [x] Duplicate-code smell; detection of applied refactorings (Extract Method, Introduce Constant, ...)
- [x] Single-agent baseline (`--mode single`) and no-context ablation (`--no-context`)
- [x] `evaluate` command: compares configurations on the same classes and writes an HTML report
- [x] Whole-test-suite check after every run; `summary.md` / `summary.json` for every run
- [x] Web UI: run the agents live, watch their messages, and see what each agent contributed

## Requirements

- Python 3.10+. No third-party packages are needed.
- A JDK (`javac` and `java` on the PATH) to compile and test the Java code.
- Maven is optional: if it is not installed (or cannot run), the bundled JUnit jars in `lib/` are used with `javac`.

## Quick start: the web UI

On Windows, double-click **`Source Code/start_ui.bat`**, or run:

```bash
cd "Source Code"
python -m refagent ui
```

The UI opens in your browser at `http://127.0.0.1:8765` and runs only on your computer.

- **Run**: choose the project, the model (local Ollama or Claude with an API key), 4 agents or the
  single-agent baseline, and the classes to refactor. While it runs, the agent diagram shows which agent is
  working, and the compile-error and test-failure arrows light up whenever feedback goes back to the
  Generator. Every FIPA-ACL message between the agents appears in the message list.
- **Results**: smells, complexity and the whole-test-suite check; what each agent contributed (plans
  written, versions generated, compile errors and behaviour changes caught, classes rescued by the feedback
  loop, time per agent); and, for each class, the plan, every attempt and a side-by-side diff.
- **Experiments**: the saved evaluations from `refagent-eval/`, compared by model, with links to the
  full reports.

An API key typed into the page is kept in memory for that run only and is never written to disk. Runs
started from the UI are saved in `Source Code/refagent-ui/`.

## Usage

Run all commands from the source folder:

```bash
cd "Source Code"
```

### 1. Find classes worth refactoring (no LLM)

```bash
python -m refagent analyze examples/shop
```

```
class                                       smells tests   LOC  NOM  WMC maxCC  smell types
com.example.shop.OrderService                   18     1    43    2   14    13  Complex Method, Long Parameter List, Magic Number
com.example.shop.InventoryManager                0     1    32    3    7     4
...
```

### 2. Connect a model

| Provider | Setup | Example |
|---|---|---|
| Claude (default) | `ANTHROPIC_API_KEY` environment variable | `--provider anthropic --model claude-sonnet-5-5` |
| OpenAI | `OPENAI_API_KEY` environment variable | `--provider openai --model gpt-4o` |
| Ollama (local, free) | Ollama running on this machine | `--provider ollama --model qwen2.5-coder:7b` |

```powershell
# Windows PowerShell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
python -m refagent check-llm
```

### 3. Let the Planner and Generator work on one class

```bash
python -m refagent plan examples/shop OrderService --generate
```

The Planner returns a refactoring plan, and the Generator writes a candidate class. The candidate is
checked (correct class name and package, balanced braces, public methods kept) but not compiled or
tested by this command. Output goes to `refagent-out/plan-<Class>-<time>/`: `plan.json`, the
candidate class, a diff and `transcript.jsonl`.

Offline (no API key), with scripted model answers:

```bash
python -m refagent plan examples/shop OrderService --generate --provider scripted --script examples/plan_demo_script.json
```

### 4. Run the full workflow

```bash
python -m refagent run examples/shop --classes OrderService InventoryManager
```

For each class: the Planner plans, the Generator writes a candidate, the Compiler builds the project and
the Tester runs the related JUnit tests. A failure goes back to the Generator with a summary of what went
wrong, and the next attempt starts. Compile and test failures share a budget of 20 attempts per class;
if it runs out, the original class is restored. The project itself is never changed: RefAgent works on
a copy in `refagent-out/<project>-<time>/workspace/`.

```
[1/2] com.example.shop.OrderService
    -> accepted, attempts=3
[2/2] com.example.shop.InventoryManager
    -> accepted, attempts=1
Classes: 2 considered, 2 attempted, 2 accepted
  com.example.shop.OrderService: smells 18 -> 1, maxCC 13 -> 5, attempts 3
```

Output: `summary.md` and `summary.json` (rates, smells, effort), `results.json` (status, attempts, compile/test failures and metrics per class), `diffs/`,
`transcript.jsonl` (every message between the agents) and `workspace/` (the refactored copy).

Offline demo (no API key): scripted model answers go through the real compile and test loop. The first
OrderService candidate does not compile, the second breaks a test, the third is accepted:

```bash
python -m refagent run examples/shop --classes OrderService InventoryManager --provider scripted --script examples/demo_script.json
```

Useful options: `--classes`, `--sample N`, `--budget N` (default 20), `--build auto|maven|javac`,
`--allow-untested`, `--git-commit`. See `python -m refagent run --help`.

### 5. Evaluate performance

`evaluate` runs several configurations on the same classes and compares them:

| Configuration | What it is |
|---|---|
| `multi` | RefAgent: Planner, Generator, Compiler, Tester, with failure feedback (up to 20 attempts per class) |
| `single` | Baseline: one LLM call rewrites the class; no Planner, no feedback (kept only if it compiles and passes the tests) |
| `no-context` | Ablation: RefAgent without the source of dependent classes |

```bash
# free, local model (Ollama); a small local model is slow, so cap the attempts per class
python -m refagent evaluate examples/benchmark --provider ollama --model qwen2.5-coder:7b --budget 5

# Claude (needs ANTHROPIC_API_KEY); prices in USD per million tokens give a cost estimate
python -m refagent evaluate examples/benchmark --configs multi single no-context --price-in 2 --price-out 10
```

The benchmark (`examples/benchmark`) has 11 purpose-built classes with typical smells (complex
conditionals, magic numbers, long parameter lists, duplicated code) and 47 JUnit tests that pass on the
original code. Any Java project with JUnit tests can be evaluated the same way.

Measures per configuration:

- **Acceptance rate**: classes whose refactoring compiled and passed all related tests
- **Compile pass rate** and **first-attempt compile rate**
- **Smell reduction** over all attempted classes (a rejected class keeps its original smells)
- **Average max cyclomatic complexity** before and after
- **Refactorings applied** (Extract Method, Introduce Constant, Simplify Method, Change Parameters, Inline/Remove Method)
- **Effort**: attempts, compile/test failures, LLM calls, tokens, time, estimated cost
- **Whole test suite** run once more on the refactored copy

Output in `refagent-eval/<project>-<time>/`:

```
report.html        one page with headline numbers, charts and tables (opens offline in any browser)
evaluation.md      the same results as Markdown tables, ready to copy into slides
evaluation.json    all numbers
multi/ single/ ... the run of each configuration: summary.md, diffs/, transcript.jsonl, workspace/
```

Each step is printed as it happens (plan ready, candidate written, compiles, tests fail ...). A test run
that takes longer than `--test-timeout` seconds (default 180), for example because a candidate has an
endless loop, is stopped and counts as a test failure.

`python -m refagent report <folder>` rebuilds `report.html` from `evaluation.json`. `--repeats N` runs
every configuration N times to see how much results vary between runs.

The numbers in the report come from the model you run it with. A run with `--provider scripted` only
demonstrates the pipeline, and the report says so at the top.

## Tests

From `Source Code`:

```bash
python -m pytest -q tests
```

## Source layout (`Source Code/`)

```
refagent/java_analysis.py   Java scanner (comments/strings stripped before parsing)
refagent/metrics.py         metrics and smell detectors
refagent/project.py         class index, dependency context, related tests
refagent/llm.py             Claude, OpenAI-compatible and Ollama clients; scripted client for tests
refagent/messages.py        typed messages with FIPA-ACL performatives, transcript log
refagent/prompts.py         role prompts
refagent/agents.py          Planner, Generator, Compiler and Tester agents
refagent/build.py           Maven and javac/JUnit build backends, log excerpts, failure parsing
refagent/controller.py      workflow controller: message routing, shared attempt budget, workspace, restore
refagent/report.py          per-run summary (rates, smells, effort, cost)
refagent/evaluate.py        configuration comparison, evaluation.md and report.html
refagent/ui.py              local web server for the UI (standard library only)
refagent/ui_static/         the UI page (HTML, CSS and JavaScript, works offline)
refagent/cli.py             command line (analyze, check-llm, plan, run, evaluate, report, ui)
start_ui.bat                Windows shortcut that opens the UI
lib/                        bundled JUnit 4 and Hamcrest jars for the javac backend
examples/shop/              small Maven project with deliberately smelly classes and JUnit tests
examples/benchmark/         evaluation benchmark: 11 smelly classes, 47 JUnit tests
tests/                      unit tests
```

## References

Design informed by: K. Oueslati, M. Lamothe and F. Khomh, "RefAgent: A Multi-agent LLM-based Framework for
Automatic Software Refactoring," arXiv:2511.03153.
