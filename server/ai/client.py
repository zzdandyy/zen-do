import asyncio
import json
import logging
import os

import httpx

logger = logging.getLogger(__name__)

# DeepSeek via Anthropic-compatible API
DEFAULT_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.deepseek.com/anthropic")
DEFAULT_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
DEFAULT_MODEL = "deepseek-v4-pro"

# Retry on transient errors (5xx, rate-limit, timeout, connection)
RETRYABLE = (
    httpx.HTTPStatusError,
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
)
MAX_RETRIES = 3
RETRY_BACKOFF = [2, 4, 8]  # seconds per attempt


def _get_config() -> tuple[str, str]:
    """Get API key and base URL from env, falling back to config file."""
    api_key = DEFAULT_API_KEY
    base_url = DEFAULT_BASE_URL

    # Try loading from server config.yaml
    try:
        import yaml
        from pathlib import Path
        for p in ["config.yaml", "server/config.yaml"]:
            cfg_path = Path(p)
            if cfg_path.exists():
                cfg = yaml.safe_load(cfg_path.read_text()) or {}
                ai_cfg = cfg.get("ai", {})
                if not api_key:
                    api_key = ai_cfg.get("api_key", "")
                base_url = ai_cfg.get("base_url", base_url)
                break
    except Exception:
        pass

    return api_key, base_url


async def call_llm(
    prompt: str,
    system: str = "",
    model: str = DEFAULT_MODEL,
    max_tokens: int | None = None,
) -> str:
    """Call LLM via Anthropic-compatible API and return the text response.

    Retries up to 2 times (3 total attempts) on transient errors:
    5xx, 429, timeouts, connection errors. 4xx (except 429) are not retried.
    """
    api_key, base_url = _get_config()
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY not set and no api_key in config.yaml")

    url = f"{base_url}/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }

    body: dict = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "thinking": {"type": "enabled", "budget_tokens": 2048},
    }
    if max_tokens:
        body["max_tokens"] = max_tokens
    if system:
        body["system"] = system

    last_error: Exception | None = None

    for attempt in range(MAX_RETRIES):
        try:
            async with httpx.AsyncClient(timeout=180.0) as client:
                resp = await client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                logger.debug(f"LLM response: {json.dumps(data, ensure_ascii=False)[:500]}")
                # Extract text blocks (skip thinking blocks when thinking is enabled)
                content = data.get("content", [])
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    texts = []
                    for block in content:
                        if isinstance(block, dict):
                            t = block.get("text", "")
                            if t:
                                texts.append(t)
                        elif isinstance(block, str):
                            texts.append(block)
                    if texts:
                        return "\n".join(texts)
                logger.error(f"Unexpected LLM response format: {json.dumps(data, ensure_ascii=False)[:500]}")
                raise ValueError(f"Unexpected LLM response format")

        except RETRYABLE as e:
            last_error = e
            # Don't retry 4xx (client errors), except 429 (rate limit)
            if isinstance(e, httpx.HTTPStatusError):
                status = e.response.status_code
                if 400 <= status < 500 and status != 429:
                    raise
            if attempt < MAX_RETRIES - 1:
                delay = RETRY_BACKOFF[attempt]
                logger.warning(
                    f"LLM call failed (attempt {attempt+1}/{MAX_RETRIES}), "
                    f"retrying in {delay}s: {e}"
                )
                await asyncio.sleep(delay)
            else:
                logger.error(f"LLM call failed after {MAX_RETRIES} attempts: {e}")
                raise

    raise last_error  # type: ignore[misc]


async def call_llm_json(
    prompt: str,
    system: str = "",
    model: str = DEFAULT_MODEL,
    max_tokens: int | None = None,
) -> dict:
    """Call LLM and parse the response as JSON."""
    text = await call_llm(prompt, system, model, max_tokens)
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    return json.loads(text)
