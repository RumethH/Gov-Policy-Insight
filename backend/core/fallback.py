"""Optional free fallback LLM (Groq) for when the demo's Gemini quota is exhausted.

Enabled only when GROQ_API_KEY is set. Uses Groq's OpenAI-compatible REST endpoint
through httpx, so it adds no extra dependency to the deployment bundle. Only answer
generation falls back; query embeddings stay on Gemini because the index was built
with gemini-embedding-001.
"""
import os
from typing import Any, Optional

import httpx
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"


def build_fallback_llm() -> Optional[Any]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return None
    model = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL)

    def _complete(prompt_value: Any) -> AIMessage:
        text = prompt_value.to_string() if hasattr(prompt_value, "to_string") else str(prompt_value)
        response = httpx.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "temperature": 0,
                "messages": [{"role": "user", "content": text}],
            },
            timeout=30,
        )
        response.raise_for_status()
        return AIMessage(content=response.json()["choices"][0]["message"]["content"])

    return RunnableLambda(_complete)
