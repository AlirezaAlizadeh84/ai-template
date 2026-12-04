import json
from collections.abc import AsyncGenerator
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from ai_template.config import settings




@retry(stop = stop_after_attempt(3),wait = wait_exponential(multiplier=1,min=1,max=10),
       retry = retry_if_exception_type(httpx.HTTPError),reraise = True)
async def ask_ollama(
    prompt: str,
    system: str = "You are a helpful AI assistant.",
    temperature: float = 0.7,
    model: str | None = None,
    response_format : dict | None = None
) -> dict:
    selected_model = model or settings.ollama_model
    payload={
                    "model": selected_model,
                    "prompt": prompt,
                    "system": system,
                    "options": {"temperature": temperature},
                    "stream": False,
                }
    if response_format is not None :
        payload["format"] = response_format
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{settings.ollama_base_url}/api/generate",
            json = payload
        )
        response.raise_for_status()

    data = response.json()
    prompt_tokens = data.get("prompt_eval_count", 0)
    completion_tokens = data.get("eval_count", 0)
    cost = (prompt_tokens * 0.10 / 1_000_000) + (
        completion_tokens * 0.20 / 1_000_000
    )

    return {
        "response": data["response"],
        "model": selected_model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost": round(cost, 8),
    }
    




async def stream_ollama(prompt: str) -> AsyncGenerator[str, None]:
    payload = {
        "model": settings.ollama_model,
        "prompt": prompt,
        "stream": True,
    }

    async with httpx.AsyncClient(timeout=60.0) as client:
        async with client.stream(
            "POST",
            f"{settings.ollama_base_url}/api/generate",
            json=payload,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line:
                    chunk = json.loads(line).get("response", "")
                    yield chunk

                    