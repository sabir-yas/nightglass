"""Where drafts come from: the Claude API, or recorded fixtures for offline runs."""

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import anthropic
import yaml

from nightglass.facts import Fact
from nightglass.handoff.prompt import SYSTEM, user_message
from nightglass.handoff.verify import Failure

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 16000  # leaves room for thinking; the reply itself is short
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "fact_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "fact_ids"],
                "additionalProperties": False,
            },
        },
        "suggested_checks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["claims", "suggested_checks"],
    "additionalProperties": False,
}


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class Bundle:
    resident_key: str  # for replay lookup; it is not sent to the model
    facts: tuple[Fact, ...]


@dataclass(frozen=True)
class Generation:
    text: str
    model: str | None = None
    latency_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    label: str | None = None  # marks recorded and injected fixtures


class LLMClient(Protocol):
    mode: str
    model: str | None

    def generate(self, bundle: Bundle, failures: tuple[Failure, ...] = ()) -> Generation: ...


class AnthropicClient:
    mode = "live"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        timeout: float = 30.0,
        effort: str | None = "low",
        sdk: anthropic.Anthropic | None = None,
    ):
        self.model = model
        self.effort = effort  # rewording is a small task; unset for models without effort
        self._sdk = sdk or anthropic.Anthropic(timeout=timeout, max_retries=1)

    def generate(self, bundle: Bundle, failures: tuple[Failure, ...] = ()) -> Generation:
        # No temperature: current models reject it.
        output_config = {"format": {"type": "json_schema", "schema": SCHEMA}}
        if self.effort:
            output_config["effort"] = self.effort
        started = time.perf_counter()
        try:
            response = self._sdk.beta.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM,
                messages=[{"role": "user", "content": user_message(bundle.facts, failures)}],
                output_config=output_config,
                # If the model declines, the API may retry on its default fallback model.
                # The model that actually answered is recorded with each draft.
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIError as error:  # includes timeouts and connection errors
            raise LLMError(f"{type(error).__name__}: {error}") from error
        latency = time.perf_counter() - started
        if response.stop_reason == "refusal":
            raise LLMError("the model declined the request")
        blocks = list(response.content)
        # After a mid-reply fallback, only the text from the final model counts.
        for index in range(len(blocks) - 1, -1, -1):
            if blocks[index].type == "fallback":
                blocks = blocks[index + 1 :]
                break
        return Generation(
            text="".join(block.text for block in blocks if block.type == "text"),
            model=response.model,
            latency_s=round(latency, 3),
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


class ReplayClient:
    """Returns recorded drafts in order, per resident. No network, no key."""

    mode = "replay"
    model = None

    def __init__(self, fixtures: dict[str, list[dict]]):
        self._queues = {key: list(drafts) for key, drafts in fixtures.items()}

    @classmethod
    def from_file(cls, path: Path) -> "ReplayClient":
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")))

    def generate(self, bundle: Bundle, failures: tuple[Failure, ...] = ()) -> Generation:
        queue = self._queues.get(bundle.resident_key)
        if not queue:
            raise LLMError("no recorded draft for this resident")
        draft = queue.pop(0)
        return Generation(text=draft["text"], label=draft["label"])
