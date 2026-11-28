"""Optional LLM integration (off by default).

OneRecon's explanations are produced by its deterministic, explainable RCA
engine. When ``ONERECON_LLM_PROVIDER`` (``anthropic`` or ``openai``) and an API
key are configured, an LLM may *rephrase* copilot answers and executive
summaries using only the facts passed to it. Failures fall back silently.
"""
from __future__ import annotations

import logging

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

SYSTEM = ("You are OneRecon Copilot, assisting financial reconciliation investigators. Answer ONLY from the JSON "
          "facts provided. Be concise and specific, cite break codes/accounts when relevant, and never invent "
          "numbers. Remind the user that final decisions rest with authorised personnel when recommending actions.")


def complete(prompt: str, max_tokens: int = 600) -> str | None:
    s = get_settings()
    if not s.llm_enabled:
        return None
    try:
        if s.llm_provider.lower() == "anthropic":
            r = httpx.post("https://api.anthropic.com/v1/messages", timeout=30,
                           headers={"x-api-key": s.llm_api_key, "anthropic-version": "2023-06-01",
                                    "content-type": "application/json"},
                           json={"model": s.llm_model, "max_tokens": max_tokens, "system": SYSTEM,
                                 "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            return "".join(b.get("text", "") for b in r.json().get("content", []))
        if s.llm_provider.lower() == "openai":
            r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=30,
                           headers={"Authorization": f"Bearer {s.llm_api_key}"},
                           json={"model": s.llm_model, "max_tokens": max_tokens,
                                 "messages": [{"role": "system", "content": SYSTEM},
                                              {"role": "user", "content": prompt}]})
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
    except Exception as exc:  # pragma: no cover - network dependent
        log.warning("LLM call failed, using deterministic answer: %s", exc)
    return None
