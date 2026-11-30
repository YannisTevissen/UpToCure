"""LLM provider abstraction for UpToCure.

Wraps the OpenAI-compatible Chat Completions API so the same code can talk to:
    * OpenAI       (default — set OPENAI_API_KEY)
    * Anthropic    (via LiteLLM or an OpenAI-compatible gateway)
    * Google       (via Gemini OpenAI-compatible endpoint)
    * Local models (Ollama, LM Studio, vLLM, llama.cpp's llama-server)

Environment variables consumed:
    LLM_PROVIDER          openai | ollama | vllm | lmstudio | custom (default: openai)
    LLM_BASE_URL          override base URL of the OpenAI-compatible server
    LLM_API_KEY           override API key (Ollama accepts "ollama")
    LLM_MODEL             chat model id for generation/synthesis
    LLM_TRANSLATION_MODEL chat model id for translation (cheap & fast)
    LLM_TRANSLATION_REASONING_EFFORT  reasoning effort for translation calls
                          (default low; empty string = model default)
    LLM_TIMEOUT_SECONDS   per-request timeout (default 120)

Default pricing-aware choices (May 2026):
    Generation:   gpt-5            ($1.25 / $10  per 1M tokens)
    Translation:  gemini-2.5-flash-lite via OpenAI-compat endpoint
                  (override LLM_TRANSLATION_MODEL=gpt-5-nano for OpenAI only)
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Iterable

from openai import OpenAI

logger = logging.getLogger(__name__)

# Two ways a translated line goes wrong in production: the model echoes the
# source ("<English> Translation: <French>") or returns it untranslated. Link
# anchor text stays in English by design, so it is left out of the check.
_ECHO_RE = re.compile(r"^.*\b(?:Translation|Traduction)\s*:\s*", re.S)
_ANCHOR_RE = re.compile(r"\[[^\]]*\]\([^)]*\)")
_ENGLISH_RE = re.compile(r"\b(?:the|and|with|which|of)\b", re.I)


def strip_echo(text: str) -> str:
    """Keep only what follows a leaked "Translation:" marker."""
    return _ECHO_RE.sub("", text)


def looks_english(text: str) -> bool:
    # ponytail: stopword count, fine for FR/ZH targets; a real language detector if more targets appear
    return len(_ENGLISH_RE.findall(_ANCHOR_RE.sub("", text))) >= 6


def untranslated_lines(markdown: str) -> int:
    """Prose lines of a translated report that leaked English (references excluded)."""
    return sum(
        1 for line in markdown.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "- [", "---"))
        and (_ECHO_RE.match(line) or looks_english(line))
    )


PROVIDER_DEFAULTS = {
    "openai":   {"base_url": "https://api.openai.com/v1",        "key_env": "OPENAI_API_KEY"},
    "ollama":   {"base_url": "http://localhost:11434/v1",        "key_env": "OLLAMA_API_KEY", "default_key": "ollama"},
    "lmstudio": {"base_url": "http://localhost:1234/v1",         "key_env": "LMSTUDIO_API_KEY", "default_key": "lm-studio"},
    "vllm":     {"base_url": "http://localhost:8000/v1",         "key_env": "VLLM_API_KEY", "default_key": "vllm"},
    "gemini":   {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
                 "key_env": "GEMINI_API_KEY"},
    "anthropic":{"base_url": "https://api.anthropic.com/v1",     "key_env": "ANTHROPIC_API_KEY"},
    "custom":   {"base_url": "http://localhost:8080/v1",         "key_env": "LLM_API_KEY", "default_key": "custom"},
}


@dataclass
class LLMConfig:
    provider: str
    base_url: str
    api_key: str
    generation_model: str
    translation_model: str
    timeout: float
    # Translation needs no deliberation: the model's default reasoning
    # tripled output tokens (and cost) in the 2026-08 ledger.
    translation_reasoning_effort: str | None = "low"

    @classmethod
    def from_env(cls) -> "LLMConfig":
        provider = os.environ.get("LLM_PROVIDER", "openai").lower()
        defaults = PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["custom"])

        base_url = os.environ.get("LLM_BASE_URL", defaults["base_url"])
        api_key = (
            os.environ.get("LLM_API_KEY")
            or os.environ.get(defaults["key_env"], "")
            or defaults.get("default_key", "")
        )

        generation_model = os.environ.get("LLM_MODEL", "gpt-5")
        translation_model = os.environ.get(
            "LLM_TRANSLATION_MODEL",
            "gpt-6-luna" if provider == "openai" else generation_model,
        )
        timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", "120"))
        effort = os.environ.get("LLM_TRANSLATION_REASONING_EFFORT", "low").strip() or None

        return cls(
            provider=provider,
            base_url=base_url,
            api_key=api_key,
            generation_model=generation_model,
            translation_model=translation_model,
            timeout=timeout,
            translation_reasoning_effort=effort,
        )


class LLMClient:
    """Thin wrapper around an OpenAI-compatible client with retry + logging."""

    def __init__(self, config: LLMConfig | None = None):
        self.config = config or LLMConfig.from_env()
        # Cumulative usage across all calls, used for cost accounting.
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        # Params this model has rejected (e.g. temperature on reasoning models).
        self._unsupported_params: set[str] = set()
        if not self.config.api_key:
            logger.warning(
                "LLM client created without an API key (provider=%s). "
                "Calls will fail until LLM_API_KEY or %s is set.",
                self.config.provider,
                PROVIDER_DEFAULTS.get(self.config.provider, {}).get("key_env", "LLM_API_KEY"),
            )
        self._client = OpenAI(
            base_url=self.config.base_url,
            api_key=self.config.api_key or "missing",
            timeout=self.config.timeout,
        )

    def chat(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        retries: int = 3,
    ) -> str:
        """Send a chat completion and return the assistant text."""
        model_id = model or self.config.generation_model
        last_error: Exception | None = None
        request_kwargs: dict = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            # Omitted entirely when unset: newer OpenAI models reject a null value.
            request_kwargs["max_tokens"] = max_tokens
        if reasoning_effort:
            # Non-reasoning models reject it; dropped below and remembered.
            request_kwargs["reasoning_effort"] = reasoning_effort
        for param in self._unsupported_params:
            request_kwargs.pop(param, None)
        for attempt in range(retries):
            try:
                completion = self._client.chat.completions.create(**request_kwargs)
                usage = getattr(completion, "usage", None)
                if usage:
                    self.total_input_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
                    self.total_output_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
                return (completion.choices[0].message.content or "").strip()
            except Exception as exc:  # noqa: BLE001 - retry transient errors
                last_error = exc
                # Newer OpenAI reasoning models reject sampling params outright;
                # drop the offending parameter and retry immediately.
                message = str(exc)
                dropped = False
                for param in ("temperature", "max_tokens", "reasoning_effort"):
                    if param in request_kwargs and f"'{param}'" in message:
                        request_kwargs.pop(param)
                        self._unsupported_params.add(param)
                        logger.info("Model %s rejects %r, retrying without it", model_id, param)
                        dropped = True
                if dropped:
                    continue
                delay = 2 ** attempt
                logger.warning("LLM call failed (attempt %d/%d): %s. Retrying in %ds.",
                               attempt + 1, retries, exc, delay)
                time.sleep(delay)
        raise RuntimeError(f"LLM call failed after {retries} attempts: {last_error}")

    # ----- convenience helpers ------------------------------------------------

    def translate(
        self,
        text: str,
        source_lang: str,
        target_lang: str,
    ) -> str:
        """Translate a single markdown block while preserving formatting."""
        system = (
            "You are a professional medical translator. Translate the user's text "
            f"from {source_lang} to {target_lang}. Preserve markdown syntax EXACTLY: "
            "do not modify URLs, anchor text inside [...], code spans, or whitespace, "
            "and keep heading, list and emphasis markers. Translate the text of "
            "headings and bold labels like any other text. Translate proper nouns conservatively. "
            "Keep the plain, factual register of the source: no em dashes, no added "
            "flourishes or hype. "
            "Return only the translation, no explanations."
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ]
        return self.chat(
            messages,
            model=self.config.translation_model,
            temperature=0.1,
            reasoning_effort=self.config.translation_reasoning_effort,
        )

    def translate_lines(
        self,
        lines: Iterable[str],
        source_lang: str,
        target_lang: str,
        batch_size: int = 25,
    ) -> list[str]:
        """Translate a list of lines, batching to reduce overhead.

        Blank lines and lines that are pure markdown noise (---, ```...) are
        not sent to the model.
        """
        lines = list(lines)
        out: list[str | None] = [None] * len(lines)
        batch: list[tuple[int, str]] = []

        def flush() -> None:
            if not batch:
                return
            sep = "\n<<<UPTOCURE-BLOCK-SEP>>>\n"
            joined = sep.join(text for _, text in batch)
            translated = self.translate(joined, source_lang, target_lang)
            parts = translated.split(sep.strip())
            if len(parts) != len(batch):
                # Model didn't preserve the separator — fall back to line-by-line
                logger.warning("Batch translation lost separators, falling back per-line")
                for idx, text in batch:
                    out[idx] = check(text, self.translate(text, source_lang, target_lang))
            else:
                for (idx, text), part in zip(batch, parts):
                    out[idx] = check(text, part.strip("\n"))
            batch.clear()

        def check(source: str, translated: str) -> str:
            translated = strip_echo(translated)
            if target_lang == "English" or not looks_english(translated):
                return translated
            retry = strip_echo(self.translate(source, source_lang, target_lang))
            if looks_english(retry):
                logger.warning("Line still looks untranslated: %.70s", source)
            return retry

        for idx, line in enumerate(lines):
            stripped = line.strip()
            # `## ` section names come from translator.HEADING_TRANSLATIONS so
            # they stay identical across reports; `### ` subheadings are translated.
            if not stripped or stripped in {"---", "```"} or stripped.startswith(("```", "## ")):
                out[idx] = line
                continue
            batch.append((idx, line))
            if len(batch) >= batch_size:
                flush()
        flush()

        return [line if value is None else value for value, line in zip(out, lines)]
