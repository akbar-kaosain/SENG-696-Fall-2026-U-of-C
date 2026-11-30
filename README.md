# RefAgent: multi-agent LLM refactoring for Java

Course project for **SENG 696: Agent-Based Software Engineering** (University of Calgary, Fall 2026).

RefAgent is a multi-agent system that uses large language models to refactor Java code automatically.
Four agents (Planner, Generator, Compiler, Tester) work through a Java project class by class. A change
is kept only if the project still compiles and the related tests still pass.

## Repository contents

| Folder | Contents |
|---|---|
| [`Reports/`](Reports) | Report 1 (MaSE requirements and design) and Report 2 (detailed development document) |
| [`Source Code/RefAgent/`](Source%20Code/RefAgent) | Python implementation, sample Java project and tests |

## Status: stage 3 (complete multi-agent workflow)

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
- [ ] Reports and demo
- [ ] Web UI

## Requirements

- Python 3.10+. No third-party packages are needed.
- A JDK (`javac` and `java` on the PATH) to compile and test the Java code.
- Maven is optional: if it is not installed (or cannot run), the bundled JUnit jars in `lib/` are used with `javac`.

## Usage

Run all commands from the source folder:

```bash
cd "Source Code/RefAgent"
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

Output: `results.json` (status, attempts, compile/test failures and metrics per class), `diffs/`,
`transcript.jsonl` (every message between the agents) and `workspace/` (the refactored copy).

Offline demo (no API key): scripted model answers go through the real compile and test loop. The first
OrderService candidate does not compile, the second breaks a test, the third is accepted:

```bash
python -m refagent run examples/shop --classes OrderService InventoryManager --provider scripted --script examples/demo_script.json
```

Useful options: `--classes`, `--sample N`, `--budget N` (default 20), `--build auto|maven|javac`,
`--allow-untested`, `--git-commit`. See `python -m refagent run --help`.

## Tests

From `Source Code/RefAgent`:

```bash
python -m pytest -q tests
```

## Source layout (`Source Code/RefAgent/`)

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
refagent/cli.py             command line (analyze, check-llm, plan, run)
lib/                        bundled JUnit 4 and Hamcrest jars for the javac backend
examples/shop/              small Maven project with deliberately smelly classes and JUnit tests
tests/                      unit tests
```

## References

Design informed by: K. Oueslati, M. Lamothe and F. Khomh, "RefAgent: A Multi-agent LLM-based Framework for
Automatic Software Refactoring," arXiv:2511.03153.
