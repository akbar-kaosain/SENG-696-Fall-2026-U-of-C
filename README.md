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

## Status: stage 2 (agents and messages)

- [x] Dependency-free Java source scanner (types, methods, fields, references)
- [x] Class and method metrics (LOC, NOM, NOF, WMC, cyclomatic complexity, parameters)
- [x] Code-smell detection with DesigniteJava-style thresholds
- [x] Project index: first-degree dependencies and related test classes
- [x] `analyze` command
- [x] LLM clients: Claude (native Messages API), OpenAI-compatible endpoints, local Ollama
- [x] Typed agent messages with FIPA-ACL performatives and a message transcript
- [x] Planner agent (JSON refactoring plan) and Generator agent (refactored class, validated before it is passed on)
- [x] `check-llm` and `plan` commands
- [ ] Compiler and Tester agents with the shared 20-attempt correction loop
- [ ] Reports and demo
- [ ] Web UI

## Requirements

Python 3.10+. No third-party packages are needed.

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
checked (correct class name and package, balanced braces, public methods kept) but not yet compiled
or tested; that is what the Compiler and Tester agents add in the next stage. Output goes to
`refagent-out/plan-<Class>-<time>/`: `plan.json`, the candidate class, a diff and `transcript.jsonl`.

Offline (no API key), with scripted model answers:

```bash
python -m refagent plan examples/shop OrderService --generate --provider scripted --script examples/plan_demo_script.json
```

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
refagent/agents.py          Planner and Generator agents
refagent/cli.py             command line (analyze, check-llm, plan)
examples/shop/              small Maven project with deliberately smelly classes and JUnit tests
tests/                      unit tests
```

## References

Design informed by: K. Oueslati, M. Lamothe and F. Khomh, "RefAgent: A Multi-agent LLM-based Framework for
Automatic Software Refactoring," arXiv:2511.03153.
