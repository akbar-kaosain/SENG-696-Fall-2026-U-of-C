"""The four specialised agents: Planner, Generator, Compiler and Tester.

Every agent receives a Message and returns a Message. Agents never call each
other directly; the RefactoringController routes messages between them.
"""
from __future__ import annotations

import json
import re

from . import prompts
from .build import BuildBackend
from .java_analysis import analyze_source, braces_balanced
from .llm import LLMClient, LLMError
from .messages import Message


class Agent:
    role = "agent"
    name = "Agent"

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def reply(self, msg: Message, mtype: str, receiver: str, **content) -> Message:
        return Message(mtype, self.name, receiver, msg.target_class, msg.attempt_index, content,
                       msg.conversation_id)

    def ask(self, system: str, user: str) -> str:
        return self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                             role=self.role)


# --------------------------------------------------------------------- helpers
def extract_json(text: str) -> dict | None:
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


def normalise_plan(raw: dict) -> dict:
    methods = raw.get("methods") or []
    if isinstance(methods, dict):  # also accept {"name": {"refactor":..,"instruction":..}}
        methods = [{"name": k, **(v if isinstance(v, dict) else {"instruction": str(v)})} for k, v in methods.items()]
    norm = []
    for m in methods:
        if not isinstance(m, dict):
            continue
        flag = m.get("refactor", True)
        flag = flag if isinstance(flag, bool) else str(flag).strip().lower() in ("true", "yes", "1")
        norm.append({"name": str(m.get("name", "?")), "refactor": flag, "instruction": str(m.get("instruction", ""))})
    top = raw.get("refactor")
    top = top if isinstance(top, bool) else str(top).strip().lower() in ("true", "yes", "1") if top is not None else None
    selected = [m for m in norm if m["refactor"]]
    refactor = bool(selected) or (bool(top) and bool(str(raw.get("class_instruction", "")).strip()))
    return {"refactor": refactor, "class_instruction": str(raw.get("class_instruction", "")), "methods": selected}


def plan_to_text(plan: dict) -> str:
    lines = []
    if plan.get("class_instruction"):
        lines.append(f"Class level: {plan['class_instruction']}")
    for m in plan.get("methods", []):
        lines.append(f"- {m['name']}: {m['instruction']}")
    return "\n".join(lines) or "(no specific steps)"


def extract_java(text: str, class_name: str) -> str | None:
    blocks = re.findall(r"```(?:java)?\s*\n(.*?)```", text, re.S)
    decl = re.compile(r"\b(class|interface|enum|record)\s+" + re.escape(class_name) + r"\b")
    cands = [b for b in blocks if decl.search(b)]
    if cands:
        return max(cands, key=len).strip() + "\n"
    if decl.search(text) and "```" not in text:
        return text.strip() + "\n"
    return None


def api_signatures(source: str) -> set[tuple[str, int]]:
    info = analyze_source(source)
    return {(m.name, m.param_count) for m in info.methods if m.visibility in ("public", "protected")}


def format_context(context: list[tuple[str, str]]) -> str:
    if not context:
        return "(none found)"
    return "\n\n".join(f"// {q}\n```java\n{src}\n```" for q, src in context)


# --------------------------------------------------------------------- agents
class PlannerAgent(Agent):
    role = "planner"
    name = "PlannerAgent"

    def handle(self, msg: Message) -> Message:
        c = msg.content
        user = prompts.PLANNER_USER.format(
            qualified_name=msg.target_class, metrics=json.dumps(c["metrics"]),
            method_metrics="\n".join(json.dumps(m) for m in c["method_metrics"]) or "(no methods)",
            smells="\n".join(json.dumps(s) for s in c["smells"]) or "(none detected)",
            source=c["source"], context=format_context(c["context"]))
        text = self.ask(prompts.PLANNER_SYSTEM, user)
        raw = extract_json(text)
        if raw is None:
            text = self.llm.chat([{"role": "system", "content": prompts.PLANNER_SYSTEM},
                                  {"role": "user", "content": user},
                                  {"role": "assistant", "content": text},
                                  {"role": "user", "content": "That was not valid JSON. Reply with ONLY the JSON object."}],
                                 role=self.role)
            raw = extract_json(text)
        if raw is None:
            return self.reply(msg, "GenerationFailed", "Controller", stage="planning",
                              reason="Planner did not return valid JSON", raw=text[:2000])
        plan = normalise_plan(raw)
        if not plan["refactor"]:
            return self.reply(msg, "NoRefactoringNeeded", "Controller", plan=plan)
        return self.reply(msg, "RefactoringPlan", "RefactoringGeneratorAgent", plan=plan)


class RefactoringGeneratorAgent(Agent):
    role = "generator"
    name = "RefactoringGeneratorAgent"

    def __init__(self, llm: LLMClient, keep_rounds: int = 3) -> None:
        super().__init__(llm)
        self.keep_rounds = keep_rounds
        self.history: list[dict] = []
        self.original = ""
        self.class_name = ""

    def _messages(self) -> list[dict]:
        head, tail = self.history[:2], self.history[2:]
        return head + tail[-2 * self.keep_rounds:]

    def _call(self) -> str:
        text = self.llm.chat(self._messages(), role=self.role)
        self.history.append({"role": "assistant", "content": text})
        return text

    def _validate(self, candidate: str | None) -> str | None:
        if candidate is None:
            return f"No Java code block containing class {self.class_name} was found in your answer."
        info = analyze_source(candidate)
        orig = analyze_source(self.original)
        if info.name != self.class_name:
            return f"The primary type must still be named {self.class_name}."
        if info.package != orig.package:
            return f"The package declaration must stay '{orig.package}'."
        if not braces_balanced(candidate):
            return "The braces in your code are unbalanced; the class is incomplete."
        if re.sub(r"\s+", "", candidate) == re.sub(r"\s+", "", self.original):
            return "Your version is identical to the original; apply the refactoring plan."
        missing = api_signatures(self.original) - api_signatures(candidate)
        if missing:
            names = ", ".join(f"{n}/{k} params" for n, k in sorted(missing))
            return f"These public/protected methods were removed or changed signature: {names}. Keep them."
        return None

    def _generate(self, msg: Message) -> Message:
        text = self._call()
        candidate = extract_java(text, self.class_name)
        problem = self._validate(candidate)
        if problem:
            self.history.append({"role": "user", "content": problem + " Return the complete file in one ```java block."})
            text = self._call()
            candidate = extract_java(text, self.class_name)
            problem = self._validate(candidate)
        if problem:
            return self.reply(msg, "GenerationFailed", "Controller", stage="generation", reason=problem)
        return self.reply(msg, "RefactoredCodeReady", "CompilerAgent", source=candidate)

    def handle(self, msg: Message) -> Message:
        c = msg.content
        if msg.type == "RefactoringPlan":
            self.original = c["source"]
            self.class_name = msg.target_class.split(".")[-1]
            user = prompts.GENERATOR_USER.format(plan=plan_to_text(c["plan"]), metrics=json.dumps(c["metrics"]),
                                                 qualified_name=msg.target_class, source=c["source"],
                                                 context=format_context(c["context"]))
            self.history = [{"role": "system", "content": prompts.GENERATOR_SYSTEM},
                            {"role": "user", "content": user}]
        else:  # CompileFixRequest, TestFixRequest or GenerationFailed feedback
            stage = {"CompileFixRequest": "compilation", "TestFixRequest": "testing"}.get(msg.type, "validation")
            self.history.append({"role": "user", "content": prompts.GENERATOR_FEEDBACK.format(
                qualified_name=msg.target_class, stage=stage, agent=msg.sender, summary=c.get("summary", ""))})
        return self._generate(msg)


class CompilerAgent(Agent):
    role = "compiler"
    name = "CompilerAgent"

    def __init__(self, llm: LLMClient, backend: BuildBackend, summarize: bool = True) -> None:
        super().__init__(llm)
        self.backend = backend
        self.summarize = summarize

    def handle(self, msg: Message) -> Message:
        res = self.backend.compile()
        if res.success:
            return self.reply(msg, "CompileSuccess", "TestAgent", duration_s=round(res.duration_s, 1))
        if res.environment_error:
            return self.reply(msg, "ToolFailure", "Controller", tool=self.backend.name, stage="compile",
                              details=res.excerpt(3000))
        excerpt = res.excerpt()
        summary = excerpt
        if self.summarize:
            try:
                summary = self.ask(prompts.COMPILER_SYSTEM, prompts.COMPILER_USER.format(
                    log=excerpt, qualified_name=msg.target_class, candidate=msg.content["source"]))
            except LLMError:
                summary = "Compiler output:\n" + excerpt
        return self.reply(msg, "CompileFixRequest", "RefactoringGeneratorAgent", summary=summary,
                          exit_code=res.exit_code, log_excerpt=excerpt[:3000])


class TestAgent(Agent):
    role = "tester"
    name = "TestAgent"

    def __init__(self, llm: LLMClient, backend: BuildBackend, summarize: bool = True) -> None:
        super().__init__(llm)
        self.backend = backend
        self.summarize = summarize

    def handle(self, msg: Message) -> Message:
        tests = msg.content.get("tests") or []
        if not tests:
            return self.reply(msg, "NoRelatedTests", "Controller")
        res = self.backend.run_tests(tests)
        if res.success:
            return self.reply(msg, "TestPass", "Controller", tests=tests, tests_run=res.tests_run,
                              duration_s=round(res.duration_s, 1))
        if res.environment_error:
            return self.reply(msg, "ToolFailure", "Controller", tool=self.backend.name, stage="test",
                              details=res.excerpt(3000))
        excerpt = res.excerpt()
        summary = excerpt
        if self.summarize:
            try:
                summary = self.ask(prompts.TESTER_SYSTEM, prompts.TESTER_USER.format(
                    failing=", ".join(res.failing_tests) or "(see output)", log=excerpt,
                    original=msg.content["original"], candidate=msg.content["source"]))
            except LLMError:
                summary = "Test output:\n" + excerpt
        return self.reply(msg, "TestFixRequest", "RefactoringGeneratorAgent", summary=summary,
                          failing_tests=res.failing_tests, log_excerpt=excerpt[:3000])
