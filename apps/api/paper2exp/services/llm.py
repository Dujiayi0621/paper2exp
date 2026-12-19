from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import settings
from ..errors import StageError


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMClient:
    """OpenAI-compatible chat client. The platform runs without it; heuristics are the fallback."""

    def __init__(self) -> None:
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    def _endpoint(self, path: str) -> str:
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}{path}"
        return f"{self.base_url}/v1{path}"

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2500,
        json_mode: bool = False,
    ) -> LLMResult:
        if not self.configured:
            raise StageError("未配置 LLM（PAPER2EXP_LLM_BASE_URL / PAPER2EXP_LLM_MODEL）", "model", hint="使用启发式模式或配置模型后重试")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            with httpx.Client(timeout=120.0) as client:
                response = client.post(self._endpoint("/chat/completions"), headers=headers, json=body)
            if response.status_code >= 400:
                raise StageError(
                    f"LLM 请求失败（HTTP {response.status_code}）: {response.text[:400]}",
                    "model",
                    hint="检查模型服务与配额，或切换为启发式模式",
                )
            data = response.json()
        except httpx.TimeoutException as exc:
            raise StageError("LLM 请求超时", "transient", hint="稍后重试") from exc
        except httpx.HTTPError as exc:
            raise StageError(f"LLM 网络错误: {exc}", "transient") from exc
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise StageError("LLM 响应格式不符合 OpenAI Chat 格式", "model") from exc
        usage = data.get("usage") or {}
        return LLMResult(
            text=text,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )

    def chat_json(self, system: str, user: str, *, max_tokens: int = 2500) -> tuple[Any, LLMResult]:
        result = self.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_mode=True,
            max_tokens=max_tokens,
        )
        return parse_json_object(result.text), result


def parse_json_object(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if not match:
            raise StageError("模型未返回合法 JSON", "model", hint="重试或改用启发式抽取")
        return json.loads(match.group(1))
