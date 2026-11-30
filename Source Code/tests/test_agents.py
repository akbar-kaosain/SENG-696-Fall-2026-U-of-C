import http.server
import json
import threading
from pathlib import Path

import pytest

from refagent.agents import (PlannerAgent, RefactoringGeneratorAgent, extract_java, extract_json,
                             normalise_plan, plan_to_text)
from refagent.llm import AnthropicLLM, LLMError, OpenAICompatibleLLM, ScriptedLLM, make_llm
from refagent.messages import Message, Transcript

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "examples" / "shop"
ORDER = SHOP / "src/main/java/com/example/shop/OrderService.java"
GOOD = Path(__file__).parent / "fixtures" / "OrderService_good.java"
Q = "com.example.shop.OrderService"
PLAN = {"refactor": True, "class_instruction": "Replace magic numbers with named constants.",
        "methods": [{"name": "computeTotal", "refactor": True,
                     "instruction": "Extract lineTotal, applyLoyaltyDiscount, applyTax, applyShipping."},
                    {"name": "formatInvoiceLine", "refactor": False, "instruction": ""}]}


def fenced(text: str) -> str:
    return "Here is the refactored class:\n```java\n" + text + "```\n"


def plan_message(plan=None) -> Message:
    src = ORDER.read_text()
    return Message("RefactoringPlan", "PlannerAgent", "RefactoringGeneratorAgent", Q, 0,
                   {"plan": normalise_plan(plan or PLAN), "source": src, "metrics": {"maxCC": 13}, "context": []})


# ----------------------------------------------------------------- parsing helpers
def test_extract_json_and_normalise_plan():
    plan = normalise_plan(extract_json("Sure!\n```json\n" + json.dumps(PLAN) + "\n```"))
    assert plan["refactor"] and [m["name"] for m in plan["methods"]] == ["computeTotal"]
    assert not normalise_plan({"refactor": False, "methods": []})["refactor"]
    dict_style = normalise_plan({"methods": {"foo": {"refactor": "yes", "instruction": "x"}}})
    assert dict_style["methods"][0]["name"] == "foo"
    assert "computeTotal" in plan_to_text(plan)
    assert extract_json("no json here") is None


def test_extract_java():
    assert extract_java(fenced(GOOD.read_text()), "OrderService").startswith("package")
    assert extract_java("no code here", "OrderService") is None
    assert extract_java("```java\nclass Other {}\n```", "OrderService") is None


# ----------------------------------------------------------------- planner
def test_planner_returns_plan_message():
    llm = ScriptedLLM({"planner": [json.dumps(PLAN)]})
    req = Message("PlanRequest", "Controller", "PlannerAgent", Q, 0,
                  {"source": ORDER.read_text(), "metrics": {}, "method_metrics": [], "smells": [], "context": []})
    reply = PlannerAgent(llm).handle(req)
    assert reply.type == "RefactoringPlan" and reply.performative == "inform"
    assert reply.receiver == "RefactoringGeneratorAgent"
    assert "OrderService" in llm.calls[0][1][1]["content"]


def test_planner_retries_once_on_bad_json_then_reports_clean_class():
    llm = ScriptedLLM({"planner": ["I think it is fine.", '{"refactor": false, "methods": []}']})
    req = Message("PlanRequest", "Controller", "PlannerAgent", Q, 0,
                  {"source": "class A {}", "metrics": {}, "method_metrics": [], "smells": [], "context": []})
    reply = PlannerAgent(llm).handle(req)
    assert reply.type == "NoRefactoringNeeded" and len(llm.calls) == 2


# ----------------------------------------------------------------- generator
def test_generator_produces_candidate():
    llm = ScriptedLLM({"generator": [fenced(GOOD.read_text())]})
    reply = RefactoringGeneratorAgent(llm).handle(plan_message())
    assert reply.type == "RefactoredCodeReady" and reply.receiver == "CompilerAgent"
    assert "applyLoyaltyDiscount" in reply.content["source"]


@pytest.mark.parametrize("bad, reason", [
    ("no code at all", "No Java code block"),
    (None, "identical to the original"),
    ("REMOVE_PUBLIC", "removed or changed signature"),
    ("PACKAGE", "package declaration"),
])
def test_generator_rejects_invalid_candidates(bad, reason):
    src = ORDER.read_text()
    if bad is None:
        bad = fenced(src)
    elif bad == "REMOVE_PUBLIC":
        bad = fenced(GOOD.read_text().replace("public String formatInvoiceLine", "private String formatInvoiceLine"))
    elif bad == "PACKAGE":
        bad = fenced(GOOD.read_text().replace("package com.example.shop;", "package com.example.other;"))
    llm = ScriptedLLM({"generator": [bad]})
    reply = RefactoringGeneratorAgent(llm).handle(plan_message())
    assert reply.type == "GenerationFailed" and reason in reply.content["reason"]
    # the agent told the model what was wrong and asked once more before giving up
    assert len(llm.calls) == 2 and reason.split()[0] in llm.calls[1][1][-1]["content"]


def test_generator_uses_feedback_and_keeps_history():
    llm = ScriptedLLM({"generator": [fenced(GOOD.read_text()), fenced(GOOD.read_text() + "\n")]})
    gen = RefactoringGeneratorAgent(llm)
    gen.handle(plan_message())
    fix = Message("CompileFixRequest", "CompilerAgent", "RefactoringGeneratorAgent", Q, 0,
                  {"summary": "ERROR SUMMARY: missing symbol applyShippingFee"})
    reply = gen.handle(fix)
    assert reply.type == "RefactoredCodeReady"
    last_prompt = llm.calls[-1][1]
    assert last_prompt[0]["role"] == "system" and "applyShippingFee" in last_prompt[-1]["content"]


def test_transcript_logs_each_message_once(tmp_path):
    t = Transcript(tmp_path / "t.jsonl")
    m = Message("PlanRequest", "Controller", "PlannerAgent", Q)
    t.log(m)
    t.log(m)
    lines = (tmp_path / "t.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["performative"] == "request"


# ----------------------------------------------------------------- HTTP clients
class _Fake(http.server.BaseHTTPRequestHandler):
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
        if self.path.endswith("/v1/messages"):
            out = {"content": [{"type": "thinking", "thinking": "", "signature": "x"},
                               {"type": "text", "text": "ready"}],
                   "stop_reason": "end_turn", "usage": {"input_tokens": 12, "output_tokens": 3}}
        else:
            out = {"choices": [{"message": {"content": "ready"}}],
                   "usage": {"prompt_tokens": 11, "completion_tokens": 1}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture()
def fake_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_openai_compatible_client(fake_server):
    llm = OpenAICompatibleLLM(model="m", api_key="sk-test", base_url=fake_server + "/v1")
    assert llm.chat([{"role": "user", "content": "hi"}], role="planner") == "ready"
    path, headers, body = _Fake.seen[-1]
    assert path == "/v1/chat/completions" and headers["authorization"] == "Bearer sk-test"
    assert body["model"] == "m" and body["temperature"] == 0.7
    assert llm.usage["planner"].prompt_tokens == 11


def test_anthropic_client_uses_native_messages_api(fake_server):
    llm = AnthropicLLM(model="claude-sonnet-5-5", api_key="sk-ant-test", base_url=fake_server)
    msgs = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "a"},
            {"role": "user", "content": "b"}]
    assert llm.chat(msgs, role="generator") == "ready"  # thinking block ignored
    path, headers, body = _Fake.seen[-1]
    assert path == "/v1/messages"
    assert headers["x-api-key"] == "sk-ant-test" and headers["anthropic-version"] == "2023-06-01"
    assert body["system"] == "be brief" and "temperature" not in body
    assert body["messages"] == [{"role": "user", "content": "a\n\nb"}]
    assert llm.usage["generator"].prompt_tokens == 12


def test_make_llm_providers():
    assert isinstance(make_llm("anthropic", api_key="k"), AnthropicLLM)
    ol = make_llm("ollama", model="qwen2.5-coder:7b")
    assert isinstance(ol, OpenAICompatibleLLM) and ol.base_url == "http://localhost:11434/v1" and not ol.api_key
    with pytest.raises(LLMError):
        make_llm("nope")
    with pytest.raises(LLMError):
        AnthropicLLM(api_key="").chat([{"role": "user", "content": "x"}])


# ----------------------------------------------------------------- CLI
def test_cli_plan_with_scripted_provider(tmp_path):
    from refagent.cli import main
    script = tmp_path / "s.json"
    script.write_text(json.dumps({"planner": [json.dumps(PLAN)], "generator": [fenced(GOOD.read_text())]}))
    code = main(["plan", str(SHOP), "OrderService", "--generate", "--provider", "scripted",
                 "--script", str(script), "-o", str(tmp_path / "out")])
    assert code == 0
    assert json.loads((tmp_path / "out/plan.json").read_text())["methods"][0]["name"] == "computeTotal"
    assert (tmp_path / "out/OrderService.diff").read_text().startswith("---")
    types = [json.loads(l)["type"] for l in (tmp_path / "out/transcript.jsonl").read_text().splitlines()]
    assert types == ["PlanRequest", "RefactoringPlan", "RefactoredCodeReady"]
