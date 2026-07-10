"""Telegram client management and authentication.

Wraps Telethon's ``TelegramClient`` with automatic reconnection, connection
retries and a one-time interactive authentication flow that is reused via a
persistent session file on disk.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import List, Optional

from telethon import TelegramClient
from telethon.errors import (
    ApiIdInvalidError,
    AuthKeyError,
    AuthKeyUnregisteredError,
    ChannelPrivateError,
    FloodWaitError,
)
from telethon.types import TypeInputPeer

from config import Settings
from logger import logger

SESSION_DIR = Path(__file__).resolve().parent / "session"


class FatalAuthError(Exception):
    """Raised when authentication cannot succeed and must not be retried."""


class ClientManager:
    """Owns the single ``TelegramClient`` instance for the application."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        SESSION_DIR.mkdir(exist_ok=True)
        session_path = str(SESSION_DIR / settings.session_name)
        self.client = TelegramClient(
            session=session_path,
            api_id=settings.api_id,
            api_hash=settings.api_hash,
            connection_retries=-1,
            auto_reconnect=True,
            retry_delay=5,
            timeout=30,
        )
        self._resolved_chats: List[TypeInputPeer] = []

    async def connect(self) -> None:
        """Connect to Telegram, retrying transient network failures."""
        last_err: Optional[Exception] = None
        for attempt in range(1, 6):
            try:
                logger.info("Connecting to Telegram (attempt %d)...", attempt)
                await self.client.connect()
                if self.client.is_connected():
                    logger.info("Connected to Telegram.")
                    return
            except (OSError, asyncio.TimeoutError, ConnectionError) as exc:
                last_err = exc
                logger.warning("Connection attempt %d failed: %s", attempt, exc)
                await asyncio.sleep(5)
        raise FatalAuthError(f"Could not connect to Telegram: {last_err}")

    async def disconnect(self) -> None:
        """Disconnect the client if connected."""
        if self.client.is_connected():
            await self.client.disconnect()
            logger.info("Disconnected from Telegram.")

    async def authenticate(self) -> None:
        """Authenticate once, reusing an existing session when possible."""
        try:
            if await self.client.is_user_authorized():
                logger.info("Authorization successful (session reused).")
                return
        except (AuthKeyError, AuthKeyUnregisteredError) as exc:
            raise FatalAuthError(
                "Stored session is invalid. Delete the session file and re-authorize."
            ) from exc

        try:
            logger.info("No valid session found - starting interactive login.")
            await self.client.start()
            logger.info("Authorization successful (new session created).")
        except ApiIdInvalidError as exc:
            raise FatalAuthError("API_ID / API_HASH are invalid.") from exc
        except (AuthKeyError, AuthKeyUnregisteredError) as exc:
            raise FatalAuthError("Authentication failed: invalid or revoked key.") from exc
        except (OSError, asyncio.TimeoutError, ConnectionError) as exc:
            raise FatalAuthError(f"Network error during login: {exc}") from exc

    async def resolve_chats(self) -> List[TypeInputPeer]:
        """Resolve configured chat identifiers to entities.

        Returns:
            List of resolved input peers, in configuration order.
        """
        resolved: List[TypeInputPeer] = []
        for chat in self.settings.target_chats:
            try:
                entity = await self.client.get_entity(chat)
                resolved.append(entity)
                logger.info("Resolved chat '%s' -> %s", chat, type(entity).__name__)
            except (ValueError, ChannelPrivateError) as exc:
                logger.warning("Skipping unresolved chat '%s': %s", chat, exc)
            except FloodWaitError as exc:
                logger.warning(
                    "FloodWait (%ss) while resolving '%s'; will retry next cycle.",
                    exc.seconds,
                    chat,
                )
            except (OSError, asyncio.TimeoutError, ConnectionError) as exc:
                logger.warning("Network error resolving '%s': %s", chat, exc)
        if not resolved:
            logger.warning("No chats could be resolved; will retry next cycle.")
        self._resolved_chats = resolved
        return resolved

    @property
    def resolved_chats(self) -> List[TypeInputPeer]:
        return self._resolved_chats
