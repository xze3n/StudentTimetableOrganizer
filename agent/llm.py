"""Chat model client: a local model served by LM Studio (OpenAI-compatible API)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

LM_STUDIO_URL = "http://localhost:1234/v1"
DEFAULT_MODEL = "qwen3.5-4b"  # chosen in Week 11 (docs/notes/week11-agent.md)


@dataclass
class CallStats:
    calls: int = 0
    seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    log: list[dict] = field(default_factory=list)


class LLM:
    """JSON and text completions at temperature 0.

    Qwen 3.5 "thinks" for over a thousand tokens by default, which takes
    minutes on a laptop CPU; ``reasoning_effort="none"`` turns that off.
    """

    def __init__(self, model: str | None = None, base_url: str = LM_STUDIO_URL, timeout: float = 300.0):
        from openai import OpenAI

        self.model = model or os.environ.get("STO_MODEL", DEFAULT_MODEL)
        self.client = OpenAI(base_url=base_url, api_key="lm-studio", timeout=timeout, max_retries=0)
        self.stats = CallStats()

    def _create(self, messages: list[dict], **kwargs):
        t0 = time.perf_counter()
        r = self.client.chat.completions.create(
            model=self.model, messages=messages, temperature=0, extra_body={"reasoning_effort": "none"}, **kwargs
        )
        elapsed = time.perf_counter() - t0
        self.stats.calls += 1
        self.stats.seconds += elapsed
        if r.usage:
            self.stats.prompt_tokens += r.usage.prompt_tokens or 0
            self.stats.completion_tokens += r.usage.completion_tokens or 0
        self.stats.log.append({"seconds": round(elapsed, 2), "kind": "json" if "response_format" in kwargs else "text"})
        return r.choices[0].message.content or ""

    def json(self, messages: list[dict], schema: dict, name: str = "reply") -> dict:
        """A reply constrained to the JSON schema. Raises ValueError if it does not parse."""
        text = self._create(
            messages,
            response_format={"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
        )
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"model reply is not valid JSON: {text[:200]!r}") from e

    def text(self, messages: list[dict]) -> str:
        return self._create(messages).strip()

    def available(self) -> bool:
        try:
            ids = [m.id for m in self.client.with_options(timeout=2.0).models.list().data]
            return self.model in ids
        except Exception:
            return False
