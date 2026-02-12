from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List
import os

import httpx

from .prompts import SYSTEM_PROMPT, build_user_prompt


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str


class LLMClient:
    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg

    def chat(self, messages: List[Dict[str, str]]) -> str:
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"

        headers = {
            "Authorization": f"Bearer {self.cfg.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.cfg.model,
            "messages": messages,
            "temperature": 0.2,
        }

        with httpx.Client(timeout=60) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        return data["choices"][0]["message"]["content"]


@dataclass
class TutorAgent:
    llm: LLMClient

    def solve(self, problem: str) -> str:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(problem)},
        ]
        return self.llm.chat(messages)


def load_agent_from_env() -> TutorAgent:
    base_url = os.getenv("EDU_AGENT_BASE_URL", "").strip()
    api_key = os.getenv("EDU_AGENT_API_KEY", "").strip()
    model = os.getenv("EDU_AGENT_MODEL", "").strip()

    if not base_url or not api_key or not model:
        raise ValueError(
            "Missing env vars. Please set EDU_AGENT_BASE_URL, EDU_AGENT_API_KEY, EDU_AGENT_MODEL in .env"
        )

    cfg = LLMConfig(
        base_url=base_url,
        api_key=api_key,
        model=model,
    )
    return TutorAgent(llm=LLMClient(cfg))
