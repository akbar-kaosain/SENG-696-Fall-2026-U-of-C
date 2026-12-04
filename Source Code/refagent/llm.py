"""LLM clients (standard library only, nothing to pip install).

* OpenAICompatibleLLM - any OpenAI-compatible /chat/completions endpoint:
  OpenAI, DeepSeek, OpenRouter, Groq, or a local Ollama / vLLM server.
* AnthropicLLM        - Claude through the native Messages API (/v1/messages).
* ScriptedLLM         - replays canned responses per agent role (tests and offline demos).

All clients take OpenAI-style messages ([{"role": "system"|"user"|"assistant", "content": str}])
and return the reply text, so the agents do not care which provider is used.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

PROVIDERS = ("anthropic", "openai", "ollama", "scripted")
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o", "ollama": "qwen2.5-coder:7b"}


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens

    def as_dict(self) -> dict:
        return {"calls": self.calls, "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens}


class LLMClient:
    """Interface: chat(messages, role) -> str. Tracks token usage per agent role."""

    model = "unknown"
    provider = "unknown"

    def __init__(self) -> None:
        self.usage: dict[str, Usage] = {}

    def _record(self, role: str, prompt_tokens: int, completion_tokens: int) -> None:
        u = self.usage.setdefault(role, Usage())
        u.calls += 1
        u.prompt_tokens += prompt_tokens
        u.completion_tokens += completion_tokens

    def total_usage(self) -> Usage:
        t = Usage()
        for u in self.usage.values():
            t.add(u)
        return t

    def chat(self, messages: list[dict], role: str = "agent") -> str:  # pragma: no cover - interface
        raise NotImplementedError


def _post_json(url: str, body: dict, headers: dict, timeout: int, retries: int) -> dict:
    """POST JSON with retries on rate limits, server errors and network failures."""
    data = json.dumps(body).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:500]
            last_err = LLMError(f"HTTP {e.code} from {url}: {detail}")
            if e.code in (429, 500, 502, 503, 504, 529) and attempt < retries:
                wait = min(60, 2 ** attempt * 3)
                try:  # rate limits say how long to wait
                    wait = max(wait, min(120, float(e.headers.get("retry-after") or 0) + 1))
                except (TypeError, ValueError):
                    pass
                time.sleep(wait)
                continue
            raise last_err from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_err = LLMError(f"Cannot reach {url}: {e}")
            if attempt < retries:
                time.sleep(min(60, 2 ** attempt * 3))
                continue
            raise last_err from e
        except json.JSONDecodeError as e:
            raise LLMError(f"Response from {url} is not JSON: {e}") from e
    raise last_err or LLMError("LLM call failed")


class OpenAICompatibleLLM(LLMClient):
    provider = "openai"

    def __init__(self, model: str, api_key: str | None = None, base_url: str | None = None,
                 temperature: float | None = 0.7, max_tokens: int = 8000, timeout: int = 300,
                 retries: int = 4) -> None:
        super().__init__()
        self.model = model
        self.api_key = api_key if api_key is not None else (
            os.environ.get("REFAGENT_API_KEY") or os.environ.get("OPENAI_API_KEY", ""))
        self.base_url = (base_url or os.environ.get("REFAGENT_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.retries = retries

    def chat(self, messages: list[dict], role: str = "agent") -> str:
        body = {"model": self.model, "messages": messages, "max_tokens": self.max_tokens}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        url = f"{self.base_url}/chat/completions"
        payload = _post_json(url, body, headers, self.timeout, self.retries)
        try:
            text = payload["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"Unexpected response format from {url}: {str(payload)[:300]}") from e
        usage = payload.get("usage") or {}
        self._record(role, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
        return text


class AnthropicLLM(LLMClient):
    """Claude via the native Messages API.

    Notes for Claude 5 models: thinking is on by default and its tokens count toward
    max_tokens, so max_tokens is set generously; non-default temperature values are
    rejected, so temperature is only sent when explicitly requested.
    """
    provider = "anthropic"
    API_VERSION = "2023-06-01"

    def __init__(self, model: str = DEFAULT_MODELS["anthropic"], api_key: str | None = None,
                 base_url: str | None = None, temperature: float | None = None, max_tokens: int = 16000,
                 timeout: int = 600, retries: int = 8) -> None:
        super().__init__()
        self.model = model
        self.api_key = api_key if api_key is not None else (
            os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("REFAGENT_API_KEY", ""))
        self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.retries = retries

    @staticmethod
    def split_messages(messages: list[dict]) -> tuple[str, list[dict]]:
        """Move system messages to the top-level system field; merge consecutive same-role turns."""
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        turns: list[dict] = []
        for m in messages:
            if m["role"] == "system":
                continue
            if turns and turns[-1]["role"] == m["role"]:
                turns[-1]["content"] += "\n\n" + m["content"]
            else:
                turns.append({"role": m["role"], "content": m["content"]})
        if turns and turns[0]["role"] != "user":
            turns.insert(0, {"role": "user", "content": "Continue."})
        return system, turns

    def chat(self, messages: list[dict], role: str = "agent") -> str:
        if not self.api_key:
            raise LLMError("No Claude API key: set ANTHROPIC_API_KEY (or pass it in the UI).")
        system, turns = self.split_messages(messages)
        body: dict = {"model": self.model, "max_tokens": self.max_tokens, "messages": turns}
        if system:
            body["system"] = system
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {"x-api-key": self.api_key, "anthropic-version": self.API_VERSION}
        url = f"{self.base_url}/v1/messages"
        payload = _post_json(url, body, headers, self.timeout, self.retries)
        blocks = payload.get("content")
        if not isinstance(blocks, list):
            raise LLMError(f"Unexpected response format from {url}: {str(payload)[:300]}")
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        if not text and payload.get("stop_reason") == "max_tokens":
            raise LLMError("Claude used the whole max_tokens budget before answering; raise --max-output-tokens.")
        usage = payload.get("usage") or {}
        self._record(role, usage.get("input_tokens", 0), usage.get("output_tokens", 0))
        return text


@dataclass
class ScriptedLLM(LLMClient):
    """Returns pre-defined responses in order, separately for each agent role.

    responses: {"planner": [...], "generator": [...], "compiler": [...], "tester": [...]}
    or a callable(role, messages) -> str.
    """
    responses: dict[str, list[str]] | Callable[[str, list[dict]], str] = field(default_factory=dict)
    calls: list[tuple[str, list[dict]]] = field(default_factory=list)

    def __post_init__(self) -> None:
        LLMClient.__init__(self)
        self._pos: dict[str, int] = {}
        self.model = "scripted"
        self.provider = "scripted"

    def chat(self, messages: list[dict], role: str = "agent") -> str:
        self.calls.append((role, messages))
        prompt_tokens = sum(len(m.get("content", "")) for m in messages) // 4
        if callable(self.responses):
            text = self.responses(role, messages)
        else:
            seq = self.responses.get(role, [])
            i = self._pos.get(role, 0)
            if not seq:
                raise LLMError(f"ScriptedLLM has no responses for role '{role}'")
            text = seq[min(i, len(seq) - 1)]
            self._pos[role] = i + 1
        self._record(role, prompt_tokens, len(text) // 4)
        return text


def make_llm(provider: str, model: str | None = None, api_key: str | None = None, base_url: str | None = None,
             temperature: float | None = None, max_tokens: int | None = None,
             script: dict | None = None) -> LLMClient:
    """Build a client for a provider name used by the CLI and the UI."""
    provider = provider.lower()
    if provider == "scripted":
        if script is None:
            raise LLMError("The scripted provider needs a script (JSON responses per role).")
        return ScriptedLLM(script)
    model = model or os.environ.get("REFAGENT_MODEL") or DEFAULT_MODELS.get(provider, "gpt-4o")
    if provider == "anthropic":
        kw = {"max_tokens": max_tokens} if max_tokens else {}
        return AnthropicLLM(model, api_key=api_key, base_url=base_url, temperature=temperature, **kw)
    if provider == "ollama":
        llm = OpenAICompatibleLLM(model, api_key="", base_url=base_url or "http://localhost:11434/v1",
                                  temperature=0.7 if temperature is None else temperature,
                                  max_tokens=max_tokens or 8000, timeout=900)
        llm.provider = "ollama"
        return llm
    if provider == "openai":
        return OpenAICompatibleLLM(model, api_key=api_key, base_url=base_url,
                                   temperature=0.7 if temperature is None else temperature,
                                   max_tokens=max_tokens or 8000)
    raise LLMError(f"Unknown provider '{provider}'. Choose one of: {', '.join(PROVIDERS)}")
