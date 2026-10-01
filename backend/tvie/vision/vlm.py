"""Optional vision-language interpretation of chart frames (Claude).

Produces an *AI visual interpretation* that is stored separately from the speaker's claim.
The prompt asks the model to report only what is visible and to say "uncertain" rather
than inferring from the narration (the transcript is given as context, flagged as a claim).
"""
from __future__ import annotations

from pathlib import Path

from tvie.llm.claude import ClaudeStructured, LLMResult

VLM_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["screen_type", "platform", "symbol", "timeframe", "observations", "drawings", "notes"],
    "properties": {
        "screen_type": {"type": "string", "enum": ["chart", "slide", "web_page", "webcam", "text", "unknown"]},
        "platform": {"type": "string", "enum": ["tradingview", "metatrader", "other", "none", "unknown"]},
        "symbol": {"type": ["string", "null"]},
        "timeframe": {"type": ["string", "null"]},
        "observations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["event_type", "direction", "visible", "confidence", "evidence"],
                "properties": {
                    "event_type": {"type": "string", "description": "Ontology event type, e.g. LIQUIDITY_SWEEP, DISPLACEMENT, FVG_CREATED, BOS, CHOCH, ORDER_BLOCK, RETRACEMENT"},
                    "direction": {"type": ["string", "null"], "enum": ["BULLISH", "BEARISH", "BUY_SIDE", "SELL_SIDE", None]},
                    "visible": {"type": "string", "enum": ["yes", "no", "uncertain"]},
                    "confidence": {"type": "number"},
                    "evidence": {"type": "string", "description": "What in the image supports this (location, candles, drawing)."},
                },
            },
        },
        "drawings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind", "label", "price_top", "price_bottom"],
                "properties": {
                    "kind": {"type": "string", "enum": ["box", "horizontal_line", "trendline", "arrow", "position_tool", "text", "other"]},
                    "label": {"type": ["string", "null"]},
                    "price_top": {"type": ["number", "null"]},
                    "price_bottom": {"type": ["number", "null"]},
                },
            },
        },
        "notes": {"type": "string"},
    },
}

SYSTEM = (
    "You analyse screenshots from trading education videos. Report only what is visibly present on the chart. "
    "The narrator's words are provided as a CLAIM, not as fact: if the chart does not visibly show what the narrator "
    "says, mark visible='no' or 'uncertain'. Never invent prices; read them from the price axis or labels only. "
    "Confidence is your probability that the observation is visibly present (0-1)."
)


class ClaudeVision:
    name = "anthropic_vlm"

    def __init__(self) -> None:
        self._c = ClaudeStructured()
        self.model = self._c.model

    def interpret(self, frame_path: Path, transcript_context: str, concepts_claimed: list[str]) -> LLMResult:
        text = (
            f"Narrator CLAIM around this moment (may be wrong): \"{transcript_context}\"\n"
            f"Concepts the narrator mentioned: {', '.join(concepts_claimed) or 'none'}.\n"
            "Describe what is visible on the chart in this frame."
        )
        return self._c.call(system=SYSTEM, text=text, schema=VLM_SCHEMA, images=[frame_path], max_tokens=4000)
