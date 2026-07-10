"""Application configuration.

Loads settings from environment variables (and an optional ``.env`` file) with
sensible defaults for the timing parameters.  Secrets (``API_ID`` / ``API_HASH``)
must be supplied via the environment; operational values fall back to defaults
so the application is runnable after only the credentials are provided.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

from logger import logger

MESSAGE_FILE = Path(__file__).resolve().parent / "message.txt"

DEFAULT_CHAT_DELAY_MIN = 45
DEFAULT_CHAT_DELAY_MAX = 75
DEFAULT_CYCLE_DELAY_MINUTES_MIN = 60
DEFAULT_CYCLE_DELAY_MINUTES_MAX = 75
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_SESSION_NAME = "tg_freelance"


class ConfigError(Exception):
    """Raised when configuration is missing or invalid."""


def _split_chats(raw: str) -> List[str]:
    """Split a raw chat string into a clean list.

    Accepts newline or comma separated values and strips surrounding
    whitespace and quotes.
    """
    if not raw:
        return []
    chats: List[str] = []
    for part in raw.replace("\n", ",").split(","):
        cleaned = part.strip().strip('"').strip("'")
        if cleaned:
            chats.append(cleaned)
    return chats


@dataclass
class Settings:
    """Validated application settings."""

    api_id: int
    api_hash: str
    session_name: str
    target_chats: List[str]
    message_text: str
    chat_delay_min: int = DEFAULT_CHAT_DELAY_MIN
    chat_delay_max: int = DEFAULT_CHAT_DELAY_MAX
    cycle_delay_minutes_min: int = DEFAULT_CYCLE_DELAY_MINUTES_MIN
    cycle_delay_minutes_max: int = DEFAULT_CYCLE_DELAY_MINUTES_MAX
    log_level: str = DEFAULT_LOG_LEVEL

    def cycle_delay_seconds_bounds(self) -> tuple[float, float]:
        """Return the cycle delay bounds expressed in seconds."""
        return (
            float(self.cycle_delay_minutes_min * 60),
            float(self.cycle_delay_minutes_max * 60),
        )


def _load_message_text() -> str:
    """Load the posted message.

    Prefers ``message.txt`` (supports multi-line text with preserved
    formatting). Falls back to the ``MESSAGE_TEXT`` environment variable.
    """
    if MESSAGE_FILE.exists():
        return MESSAGE_FILE.read_text(encoding="utf-8").strip()
    return os.getenv("MESSAGE_TEXT", "").strip()


def load_settings() -> Settings:
    """Load, validate and return application settings.

    Raises:
        ConfigError: if a required value is missing or validation fails.
    """
    load_dotenv()

    api_id_raw = os.getenv("API_ID")
    api_hash = os.getenv("API_HASH")
    session_name = os.getenv("SESSION_NAME") or DEFAULT_SESSION_NAME
    target_chats_raw = os.getenv("TARGET_CHATS", "")
    message_text = _load_message_text()

    chat_delay_min = int(os.getenv("CHAT_DELAY_MIN", str(DEFAULT_CHAT_DELAY_MIN)))
    chat_delay_max = int(os.getenv("CHAT_DELAY_MAX", str(DEFAULT_CHAT_DELAY_MAX)))
    cycle_delay_minutes_min = int(
        os.getenv("CYCLE_DELAY_MINUTES_MIN", str(DEFAULT_CYCLE_DELAY_MINUTES_MIN))
    )
    cycle_delay_minutes_max = int(
        os.getenv("CYCLE_DELAY_MINUTES_MAX", str(DEFAULT_CYCLE_DELAY_MINUTES_MAX))
    )
    log_level = (os.getenv("LOG_LEVEL") or DEFAULT_LOG_LEVEL).upper()

    errors: List[str] = []
    if not api_id_raw:
        errors.append("API_ID is required (set it in the environment or .env file).")
    if not api_hash:
        errors.append("API_HASH is required (set it in the environment or .env file).")

    api_id: int = 0
    if api_id_raw:
        try:
            api_id = int(api_id_raw)
        except ValueError:
            errors.append("API_ID must be an integer.")

    target_chats = _split_chats(target_chats_raw)
    if not target_chats:
        errors.append(
            "TARGET_CHATS is required (comma or newline separated chat identifiers)."
        )
    if not message_text:
        errors.append("MESSAGE_TEXT is required (set it in message.txt or MESSAGE_TEXT).")
    if len(target_chats) == 1:
        logger.warning(
            "Only 1 chat configured. The between-chat delay will not apply; "
            "the bot waits only the cycle delay after that chat. Add more chats "
            "to TARGET_CHATS (comma separated, on a single line)."
        )

    if chat_delay_max < chat_delay_min:
        errors.append("CHAT_DELAY_MAX must be >= CHAT_DELAY_MIN.")
    if cycle_delay_minutes_max < cycle_delay_minutes_min:
        errors.append("CYCLE_DELAY_MINUTES_MAX must be >= CYCLE_DELAY_MINUTES_MIN.")
    if chat_delay_min < 30:
        logger.warning(
            "CHAT_DELAY_MIN is below 30s; this increases FloodWait risk on Telegram."
        )
    allowed_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    if log_level not in allowed_levels:
        errors.append(f"LOG_LEVEL must be one of {sorted(allowed_levels)}.")

    if errors:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(errors))

    return Settings(
        api_id=api_id,
        api_hash=api_hash,
        session_name=session_name,
        target_chats=target_chats,
        message_text=message_text,
        chat_delay_min=chat_delay_min,
        chat_delay_max=chat_delay_max,
        cycle_delay_minutes_min=cycle_delay_minutes_min,
        cycle_delay_minutes_max=cycle_delay_minutes_max,
        log_level=log_level,
    )
