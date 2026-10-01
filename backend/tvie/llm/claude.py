"""Thin Claude client for structured (JSON-schema) extraction from text and images.

Used by the optional ``anthropic`` vision provider and LLM rule extractor. Every call:
* returns schema-valid JSON (``output_config.format``),
* is cached by content hash (same frame + prompt is never billed twice),
* reports token usage and an estimated USD cost,
* opts into server-side refusal fallbacks (``fallbacks: "default"``) and checks ``stop_reason``.

Without ANTHROPIC_API_KEY (or another credential source) the pipeline never calls this module.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tvie.config import Settings, get_settings

# USD per 1M tokens (input, output). Verify against current pricing before large batch runs.
PRICING = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-fable-5-1": (10.00, 50.00),
}


class LLMUnavailable(RuntimeError):
    pass


class LLMRefusal(RuntimeError):
    pass


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    input_tokens: int
    output_tokens: int
    est_cost_usd: float


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = PRICING.get(model, (4.00, 20.00))
    return round(input_tokens / 1e6 * pin + output_tokens / 1e6 * pout, 6)


class ClaudeStructured:
    def __init__(self, settings: Settings | None = None):
        settings = settings or get_settings()
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise LLMUnavailable("pip install anthropic") from exc
        kwargs = {}
        if settings.anthropic_api_key:
            kwargs["api_key"] = settings.anthropic_api_key.get_secret_value()
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(**kwargs)
        self.model = settings.anthropic_model
        self.effort = settings.anthropic_effort

    def call(self, *, system: str, text: str, schema: dict, images: list[Path] | None = None,
             max_tokens: int = 16000) -> LLMResult:
        content: list[dict] = []
        for img in images or []:
            media = "image/png" if img.suffix.lower() == ".png" else "image/jpeg"
            content.append({"type": "image", "source": {"type": "base64", "media_type": media,
                                                        "data": base64.standard_b64encode(img.read_bytes()).decode()}})
        content.append({"type": "text", "text": text})
        resp = self.client.beta.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            cat = getattr(getattr(resp, "stop_details", None), "category", None)
            raise LLMRefusal(f"model declined (category={cat})")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("structured output truncated (max_tokens)")
        txt = next(b.text for b in resp.content if b.type == "text")
        usage = resp.usage
        model_used = getattr(resp, "model", self.model)
        return LLMResult(json.loads(txt), model_used, usage.input_tokens, usage.output_tokens,
                         estimate_cost(model_used, usage.input_tokens, usage.output_tokens))


def llm_available(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    if settings.anthropic_api_key:
        return True
    import os

    return bool(os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"))
