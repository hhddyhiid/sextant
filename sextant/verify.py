"""The optional language layer, and its guard.

With a model configured, the model writes the prose of the memo. It is not allowed to add a
number: every number in its text is checked against the evidence the tools returned, and a
sentence that invents one is rejected in favour of the deterministic wording.
"""
from __future__ import annotations

import json
from typing import Any

from . import config
from .http import JsonClient, UpstreamError
from .memo import unsupported_numbers
from .tools import Evidence

SYSTEM = (
    "You are the narrator of an investigation memo about a Solana token. You are given the evidence "
    "the agent's tools returned. Write 2-3 sentences of plain, factual prose for a reader deciding "
    "whether to sell.\n"
    "Rules: use only numbers that appear in the evidence, in the same form; never invent, round to a "
    "different figure, or estimate; do not give financial advice; do not name a price target; if the "
    "evidence is missing something, say it is unknown. A checker rejects any number you write that the "
    "evidence does not contain."
)


def available() -> bool:
    return bool(config.LLM_KEY)


def narrate(evidence: list[Evidence], memo: dict[str, Any], http: JsonClient) -> dict[str, Any]:
    """Return {"text", "source", "rejected"} — source is "model" only if every number checked out."""
    if not available():
        return {"text": "", "source": "deterministic", "rejected": []}
    payload = {
        "model": config.LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps({
                "evidence": [item.as_dict() for item in evidence],
                "verdict": memo["verdict"],
                "claims": [claim["text"] for claim in memo["claims"]],
            }, indent=1)},
        ],
        "temperature": 0.2,
        "max_tokens": 250,
    }
    try:
        data = http.post_json(f"{config.LLM_BASE}/chat/completions", payload,
                              headers={"Authorization": f"Bearer {config.LLM_KEY}"}, source="llm")
    except UpstreamError as exc:
        return {"text": "", "source": "deterministic", "rejected": [f"model unavailable: {exc}"]}
    text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    if not text:
        return {"text": "", "source": "deterministic", "rejected": ["model returned nothing"]}
    bad = unsupported_numbers(text, evidence)
    if bad:
        return {"text": "", "source": "deterministic", "rejected": [f"rejected numbers {bad}"]}
    return {"text": text, "source": "model", "rejected": []}
