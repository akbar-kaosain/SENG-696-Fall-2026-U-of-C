# RefAgent: multi-agent LLM refactoring for Java

Course project for **SENG 696: Agent-Based Software Engineering** (University of Calgary, Fall 2026).

It is a re-implementation of the workflow in *RefAgent: A Multi-agent LLM-based Framework for
Automatic Software Refactoring* (Oueslati, Lamothe and Khomh, arXiv 2511.03153). Four agents
(Planner, Generator, Compiler, Tester) refactor a Java project class by class. A change is kept
only if the project still compiles and the related tests still pass. The design is documented in
`../../Reports` (Report 1: MaSE design; Report 2: detailed design).

## Status: stage 1 (analysis foundation)

- [x] Dependency-free Java source scanner (types, methods, fields, references)
- [x] Class and method metrics (LOC, NOM, NOF, WMC, cyclomatic complexity, parameters)
- [x] Code-smell detection with DesigniteJava-style thresholds
- [x] Project index: first-degree dependencies and related test classes
- [x] `analyze` command
- [ ] LLM client and agent messages
- [ ] Planner and Generator agents
- [ ] Compiler and Tester agents with the shared 20-attempt correction loop
- [ ] Reports and demo

## Requirements

Python 3.10+. No third-party packages are needed.

## Usage

```bash
python -m refagent analyze examples/shop
```

Expected output:

```
class                                       smells tests   LOC  NOM  WMC maxCC  smell types
com.example.shop.OrderService                   18     1    43    2   14    13  Complex Method, Long Parameter List, Magic Number
com.example.shop.InventoryManager                0     1    32    3    7     4
...
```

## Tests

```bash
python -m pytest -q tests
```

## Layout

```
refagent/java_analysis.py   Java scanner (comments/strings stripped before parsing)
refagent/metrics.py         metrics and smell detectors
refagent/project.py         class index, dependency context, related tests
refagent/cli.py             command line
examples/shop/              small Maven project with deliberately smelly classes and JUnit tests
tests/                      unit tests
```
