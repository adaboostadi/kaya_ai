"""Optional LLM access (stdlib only). Used ONLY to read fields out of messy documents.

The LLM never decides a verdict and never does math. Every value it returns must come with an
exact quote, and code checks that the quote is really in the document before using it.

Configure with environment variables:
  ANTHROPIC_API_KEY                      -> Anthropic Messages API (ANTHROPIC_BASE_URL to override the host)
  OPENAI_API_KEY                         -> OpenAI Chat Completions API
  LLM_BASE_URL (+ optional OPENAI_API_KEY) -> any OpenAI-compatible server, e.g. a local
                                            Ollama at http://localhost:11434/v1 (fully offline)
  LLM_PROVIDER = anthropic | openai      (optional; picked automatically from the keys)
  LLM_MODEL                              (required for OpenAI / local servers)
  LLM_MAX_TOKENS                         (default 8000; thinking tokens count toward it on newer models)
  LLM_TEMPERATURE                        (optional, OpenAI-compatible only; not sent unless set, because
                                          some reasoning models reject it)
  ANTHROPIC_VERSION                      (default 2026-10-21)
  GEARSHIFT_NO_LLM=1                     -> force regex-only mode
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"   # Claude Haiku 5.5 (platform.claude.com/docs/en/models/overview)
ANTHROPIC_VERSION = "2026-10-21"                 # latest API version; this version rejects `temperature`


class LLMStats:
    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.seconds = 0.0
        self.errors: list[str] = []
        self.model: str | None = None

    def as_dict(self) -> dict:
        return {"llm_calls": self.calls, "llm_model": self.model, "llm_input_tokens": self.input_tokens,
                "llm_output_tokens": self.output_tokens, "llm_seconds": round(self.seconds, 2),
                "llm_errors": self.errors}


def provider() -> str | None:
    if os.getenv("GEARSHIFT_NO_LLM"):
        return None
    p = (os.getenv("LLM_PROVIDER") or "").lower().strip()
    if p in ("anthropic", "openai"):
        return p
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.getenv("OPENAI_API_KEY") or os.getenv("LLM_BASE_URL"):
        return "openai"
    return None


def available() -> bool:
    return provider() is not None


def _post(url: str, headers: dict, body: dict, timeout: int = int(os.getenv("LLM_TIMEOUT") or 180)) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _parse_json(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        i, j = text.find(open_c), text.rfind(close_c)
        if i != -1 and j > i:
            try:
                return json.loads(text[i:j + 1])
            except Exception:
                continue
    return None


def complete_json(system: str, user: str, stats: LLMStats, max_tokens: int | None = None):
    """Return parsed JSON from the model, or None on any failure (failure is recorded in stats)."""
    prov = provider()
    if prov is None:
        return None
    t0 = time.time()
    max_tokens = max_tokens or int(os.getenv("LLM_MAX_TOKENS") or 8000)
    try:
        if prov == "anthropic":
            model = os.getenv("LLM_MODEL") or DEFAULT_ANTHROPIC_MODEL
            stats.model = model
            base = (os.getenv("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
            resp = _post(f"{base}/v1/messages",
                         {"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                          "anthropic-version": os.getenv("ANTHROPIC_VERSION") or ANTHROPIC_VERSION,
                          "content-type": "application/json"},
                         {"model": model, "max_tokens": max_tokens, "system": system,
                          "messages": [{"role": "user", "content": user}]})
            # thinking blocks (if any) are skipped; only text blocks carry the answer
            text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
            if resp.get("stop_reason") == "max_tokens":
                stats.errors.append("response cut off at max_tokens; raise LLM_MAX_TOKENS")
            u = resp.get("usage", {})
            stats.input_tokens += int(u.get("input_tokens", 0))
            stats.output_tokens += int(u.get("output_tokens", 0))
        else:
            model = os.getenv("LLM_MODEL")
            if not model:
                raise RuntimeError("set LLM_MODEL for OpenAI-compatible providers")
            stats.model = model
            base = (os.getenv("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
            key = os.getenv("OPENAI_API_KEY") or "local"
            body = {"model": model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if os.getenv("LLM_TEMPERATURE"):
                body["temperature"] = float(os.environ["LLM_TEMPERATURE"])
            resp = _post(f"{base}/chat/completions",
                         {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, body)
            text = resp["choices"][0]["message"]["content"] or ""
            if resp["choices"][0].get("finish_reason") == "length":
                stats.errors.append("response cut off at the model's length limit")
            u = resp.get("usage", {})
            stats.input_tokens += int(u.get("prompt_tokens", 0))
            stats.output_tokens += int(u.get("completion_tokens", 0))
        stats.calls += 1
        return _parse_json(text)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode(errors="replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        stats.errors.append(f"HTTP {e.code}: {body}")
        return None
    except (OSError, KeyError, IndexError, TypeError, RuntimeError, ValueError) as e:
        # OSError covers URLError, timeouts and connection resets: never crash a run over the optional LLM
        stats.errors.append(f"{type(e).__name__}: {e}")
        return None
    finally:
        stats.seconds += time.time() - t0
