"""Typed inter-agent messages with FIPA-ACL style performatives, and a transcript log."""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

# Message type -> FIPA ACL performative (see Report 2, Table 12)
PERFORMATIVES = {
    "PlanRequest": "request",
    "RefactoringPlan": "inform",
    "NoRefactoringNeeded": "inform",
    "RefactoredCodeReady": "request",
    "CompileSuccess": "inform",
    "CompileFixRequest": "request",
    "TestPass": "inform",
    "TestFixRequest": "request",
    "NoRelatedTests": "inform",
    "GenerationFailed": "failure",
    "RejectCandidate": "failure",
    "ToolFailure": "failure",
}


@dataclass
class Message:
    type: str
    sender: str
    receiver: str
    target_class: str
    attempt_index: int = 0
    content: dict[str, Any] = field(default_factory=dict)
    conversation_id: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: float = field(default_factory=time.time)

    @property
    def performative(self) -> str:
        return PERFORMATIVES.get(self.type, "inform")

    def to_dict(self, max_field: int = 4000) -> dict:
        d = asdict(self)
        d["performative"] = self.performative
        # keep the transcript readable: truncate very long content fields
        d["content"] = {k: (v[:max_field] + f"... [{len(v) - max_field} chars truncated]"
                            if isinstance(v, str) and len(v) > max_field else v)
                        for k, v in self.content.items()}
        return d


class Transcript:
    """Append-only JSONL log of every message exchanged between agents."""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.messages: list[Message] = []
        self._ids: set[str] = set()
        self.on_log = None  # optional observer, called with every new message
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, msg: Message) -> Message:
        if msg.id in self._ids:  # a reply that is forwarded to the next agent is logged only once
            return msg
        self._ids.add(msg.id)
        self.messages.append(msg)
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(msg.to_dict(), ensure_ascii=False) + "\n")
        if self.on_log:
            self.on_log(msg)
        return msg
