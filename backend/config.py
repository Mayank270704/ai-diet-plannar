"""Configuration and .env loading.

A ~20-line dotenv reader beats adding a dependency for this. Values already in
the real environment always win over the file, which is what you want in
production.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path = None) -> None:
    """Populate os.environ from a .env file without overriding real env vars."""
    env_path = path or (ROOT / ".env")
    try:
        raw = env_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class Settings:
    """Read once at import time, after `load_dotenv()`."""

    def __init__(self) -> None:
        self.host = os.environ.get("HOST", "127.0.0.1")
        self.port = _int("PORT", 8000)
        self.debug = _bool("DEBUG", False)

        # Claude
        self.anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        self.anthropic_model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")
        self.ai_max_tokens = _int("AI_MAX_TOKENS", 1200)
        self.ai_timeout_seconds = _int("AI_TIMEOUT_SECONDS", 30)
        self.ai_enabled = _bool("AI_ENABLED", True)

        # CORS: comma-separated origins. Default is permissive *for local dev
        # only* - the frontend is normally served from this same origin.
        origins = os.environ.get(
            "CORS_ALLOWED_ORIGINS",
            "http://localhost:8000,http://127.0.0.1:8000,"
            "http://localhost:5500,http://127.0.0.1:5500")
        self.cors_origins = [o.strip() for o in origins.split(",") if o.strip()]

        self.rate_limit_per_minute = _int("RATE_LIMIT_PER_MINUTE", 60)

    @property
    def claude_configured(self) -> bool:
        return bool(self.ai_enabled and self.anthropic_api_key)

    def public_dict(self) -> dict:
        """Safe to send to the browser - never includes the key itself."""
        return {
            "ai_enabled": self.ai_enabled,
            "claude_configured": self.claude_configured,
            "model": self.anthropic_model if self.claude_configured else None,
        }


load_dotenv()
settings = Settings()
