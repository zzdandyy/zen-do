"""
Speech-to-text via OpenAI Whisper API (or compatible).

Configure in server/config.yaml:
    asr:
      provider: "openai"       # openai | local | mock
      api_key: "sk-..."        # defaults to ANTHROPIC_API_KEY env
      model: "whisper-1"
      base_url: "https://api.openai.com/v1"  # or compatible endpoint
"""
import logging
import os
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

DEFAULT_ASR_MODEL = "whisper-1"
DEFAULT_ASR_BASE = "https://api.openai.com/v1"


def _get_asr_config() -> dict:
    """Load ASR config from config.yaml or env."""
    cfg = {"provider": None, "api_key": None, "model": DEFAULT_ASR_MODEL,
           "base_url": DEFAULT_ASR_BASE}

    # Try config.yaml
    try:
        import yaml
        for p in ["config.yaml", "server/config.yaml"]:
            cfg_path = Path(p)
            if cfg_path.exists():
                data = yaml.safe_load(cfg_path.read_text()) or {}
                asr_cfg = data.get("asr", {})
                cfg["provider"] = asr_cfg.get("provider")
                cfg["model"] = asr_cfg.get("model", DEFAULT_ASR_MODEL)
                cfg["base_url"] = asr_cfg.get("base_url", DEFAULT_ASR_BASE)
                if asr_cfg.get("api_key"):
                    cfg["api_key"] = asr_cfg["api_key"]
                break
    except Exception:
        pass

    # Fallback: use ANTHROPIC_API_KEY as ASR key too (if same provider)
    if not cfg["api_key"]:
        cfg["api_key"] = os.getenv("ANTHROPIC_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")

    return cfg


async def transcribe_audio(file_path: str) -> str:
    """Transcribe audio file to text. Returns transcript string."""
    cfg = _get_asr_config()

    if not cfg["provider"] or cfg["provider"] == "mock":
        raise NotImplementedError(
            "ASR not configured. Add 'asr' section to config.yaml:\n"
            "  asr:\n"
            "    provider: openai\n"
            "    api_key: sk-...\n"
            "    model: whisper-1\n"
            "Or for MVP: use Android on-device SpeechRecognizer and send "
            "transcript directly in mobile.voice raw_data."
        )

    if cfg["provider"] == "openai":
        return await _transcribe_openai(file_path, cfg)

    raise NotImplementedError(f"Unknown ASR provider: {cfg['provider']}")


async def _transcribe_openai(file_path: str, cfg: dict) -> str:
    """Transcribe using OpenAI Whisper API."""
    if not cfg["api_key"]:
        raise RuntimeError("No API key configured for ASR")

    url = f"{cfg['base_url']}/audio/transcriptions"

    async with httpx.AsyncClient(timeout=60.0) as client:
        with open(file_path, "rb") as f:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {cfg['api_key']}"},
                files={"file": (Path(file_path).name, f, "audio/aac")},
                data={"model": cfg["model"]},
            )
        resp.raise_for_status()
        result = resp.json()
        text = result.get("text", "")
        logger.info(f"ASR: {len(text)} chars from {file_path}")
        return text
