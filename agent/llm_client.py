"""Unified async LLM client supporting Gemini, OpenAI, Anthropic, and deterministic fallback."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from agent.config import Settings, get_settings

logger = logging.getLogger("afra.llm")


class LLMClient:
    """Thin HTTP-based LLM client with zero heavy SDK lock-in and graceful fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def provider(self) -> str:
        return self.settings.active_llm_provider()

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        timeout: float = 25.0,
    ) -> dict[str, Any] | None:
        """Return parsed JSON from the active LLM provider, or None if unavailable."""
        raw = await self.complete_text(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout=timeout,
            json_mode=True,
        )
        if not raw:
            return None
        return _extract_json(raw)

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.15,
        timeout: float = 30.0,
        json_mode: bool = False,
    ) -> str | None:
        """Invoke active LLM provider over HTTPS. Returns None on deterministic mode or failure."""
        provider = self.provider
        if provider == "deterministic":
            return None

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                if provider == "gemini":
                    return await self._call_gemini(client, system_prompt, user_prompt, temperature, json_mode)
                if provider == "openai":
                    return await self._call_openai(client, system_prompt, user_prompt, temperature, json_mode)
                if provider == "anthropic":
                    return await self._call_anthropic(client, system_prompt, user_prompt, temperature)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM provider '%s' failed (%s); falling back to deterministic engine.", provider, exc)
            return None
        return None

    async def _call_gemini(
        self,
        client: httpx.AsyncClient,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        json_mode: bool,
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.gemini_model}:generateContent"
        )
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        resp = await client.post(
            url,
            params={"key": self.settings.gemini_api_key},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]

    async def _call_openai(
        self,
        client: httpx.AsyncClient,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        json_mode: bool,
    ) -> str:
        url = f"{self.settings.openai_base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.settings.openai_model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        resp = await client.post(
            url,
            headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    async def _call_anthropic(
        self,
        client: httpx.AsyncClient,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> str:
        url = "https://api.anthropic.com/v1/messages"
        payload = {
            "model": self.settings.anthropic_model,
            "max_tokens": 2048,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        resp = await client.post(
            url,
            headers={
                "x-api-key": self.settings.anthropic_api_key,
                "anthropic-version": "2023-06-01",
            },
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["content"][0]["text"]


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"items": parsed}
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return parsed if isinstance(parsed, dict) else {"items": parsed}
            except json.JSONDecodeError:
                return None
    return None
