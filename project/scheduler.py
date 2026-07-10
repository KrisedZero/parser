"""Message scheduler and sender.

Implements the strictly sequential, single-loop posting algorithm with full
error handling: FloodWait sleeping, automatic reconnection, per-chat failure
isolation (retry on next cycle) and no duplicate sends within a cycle.
"""

from __future__ import annotations

import asyncio
import enum
import random
from asyncio import Event
from dataclasses import dataclass
from typing import List, Optional

from telethon import TelegramClient
from telethon.errors import (
    AuthKeyError,
    ChannelPrivateError,
    ChatWriteForbiddenError,
    FloodWaitError,
    UserBannedInChannelError,
)
from telethon.types import TypeInputPeer

from config import Settings
from logger import logger
from telegram_client import ClientManager


class ErrorCategory(enum.Enum):
    """Classification of send failures."""

    OK = "ok"
    FLOOD_WAIT = "flood_wait"
    PERMANENT_CHAT = "permanent_chat"
    CHAT_GONE = "chat_gone"
    NETWORK = "network"
    RECOVERABLE_RPC = "recoverable_rpc"
    FATAL = "fatal"


@dataclass
class SendResult:
    """Outcome of a single send attempt."""

    success: bool
    category: ErrorCategory
    error: Optional[str] = None


def classify(exc: Exception) -> ErrorCategory:
    """Map an exception to an :class:`ErrorCategory`."""
    if isinstance(exc, FloodWaitError):
        return ErrorCategory.FLOOD_WAIT
    if isinstance(exc, (ChatWriteForbiddenError, UserBannedInChannelError)):
        return ErrorCategory.PERMANENT_CHAT
    if isinstance(exc, (ChatNotFoundError, ChannelPrivateError)):
        return ErrorCategory.CHAT_GONE
    if isinstance(exc, (AuthKeyError,)):
        return ErrorCategory.FATAL
    if isinstance(exc, (OSError, asyncio.TimeoutError, ConnectionError)):
        return ErrorCategory.NETWORK
    if isinstance(exc, Exception):
        return ErrorCategory.RECOVERABLE_RPC
    return ErrorCategory.RECOVERABLE_RPC


async def cancellable_sleep(seconds: float, stop_event: Event, step: float = 1.0) -> None:
    """Sleep for ``seconds`` but wake early if ``stop_event`` is set."""
    remaining = seconds
    while remaining > 0 and not stop_event.is_set():
        await asyncio.sleep(min(step, remaining))
        remaining -= step


@dataclass
class SendStats:
    sent: int = 0
    skipped: int = 0


class Sender:
    """Sends a single message to a single chat with full error handling."""

    def __init__(self, client: TelegramClient, stop_event: Event) -> None:
        self.client = client
        self.stop_event = stop_event

    async def send(self, entity: TypeInputPeer, text: str) -> SendResult:
        """Send ``text`` to ``entity``, handling FloodWait by sleeping.

        Network and RPC errors are caught and returned as a failed
        :class:`SendResult` so the scheduler continues.  Fatal errors are
        re-raised so the application can shut down.
        """
        try:
            await self.client.send_message(entity, text)
            return SendResult(success=True, category=ErrorCategory.OK)
        except FloodWaitError as exc:
            logger.warning(
                "FloodWait: sleeping %ss before retrying this chat.", exc.seconds
            )
            await cancellable_sleep(exc.seconds, self.stop_event)
            if self.stop_event.is_set():
                return SendResult(
                    success=False, category=ErrorCategory.FLOOD_WAIT, error=str(exc)
                )
            try:
                await self.client.send_message(entity, text)
                return SendResult(success=True, category=ErrorCategory.OK)
            except FloodWaitError as exc2:
                logger.warning(
                    "FloodWait again (%ss); will retry on next cycle.", exc2.seconds
                )
                return SendResult(
                    success=False, category=ErrorCategory.FLOOD_WAIT, error=str(exc2)
                )
        except (ChatWriteForbiddenError, UserBannedInChannelError) as exc:
            logger.warning("Permanent chat error, skipping: %s", exc)
            return SendResult(
                success=False, category=ErrorCategory.PERMANENT_CHAT, error=str(exc)
            )
        except (ValueError, ChannelPrivateError) as exc:
            logger.warning("Chat unavailable, will retry next cycle: %s", exc)
            return SendResult(
                success=False, category=ErrorCategory.CHAT_GONE, error=str(exc)
            )
        except (AuthKeyError,) as exc:
            logger.critical("Fatal authentication error: %s", exc)
            raise
        except (OSError, asyncio.TimeoutError, ConnectionError) as exc:
            logger.warning("Network error during send: %s", exc)
            return SendResult(
                success=False, category=ErrorCategory.NETWORK, error=str(exc)
            )
        except Exception as exc:  # noqa: BLE001 - recoverable RPC / unexpected
            logger.error("Recoverable RPC/unexpected error during send: %s", exc)
            return SendResult(
                success=False, category=ErrorCategory.RECOVERABLE_RPC, error=str(exc)
            )


class Scheduler:
    """Runs the infinite sequential posting loop."""

    def __init__(self, manager: ClientManager, settings: Settings, stop_event: Event) -> None:
        self.manager = manager
        self.settings = settings
        self.stop_event = stop_event
        self.sender = Sender(manager.client, stop_event)

    async def _ensure_connected(self) -> bool:
        """Ensure the client is connected, reconnecting if necessary."""
        if self.manager.client.is_connected():
            return True
        logger.warning("Client disconnected; attempting to reconnect...")
        try:
            await self.manager.connect()
            logger.info("Reconnected successfully.")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.error("Reconnect failed: %s", exc)
            return False

    async def run(self) -> None:
        """Execute the posting cycle forever until ``stop_event`` is set."""
        cycle_number = 0
        while not self.stop_event.is_set():
            cycle_number += 1
            logger.info("=== Scheduler cycle #%d started ===", cycle_number)

            chats = await self.manager.resolve_chats()
            if not chats:
                logger.warning("No resolvable chats; sleeping before retry.")
                await self._sleep_cycle()
                continue

            attempted: set[int] = set()
            total = len(chats)
            sent_count = 0

            for index, chat in enumerate(chats, start=1):
                if self.stop_event.is_set():
                    logger.info("Stop requested; ending cycle early.")
                    break
                chat_id = id(chat)
                if chat_id in attempted:
                    continue
                attempted.add(chat_id)

                if not await self._ensure_connected():
                    logger.error("Cannot connect; skipping remaining chats this cycle.")
                    break

                result = await self.sender.send(chat, self.settings.message_text)
                if result.success:
                    sent_count += 1
                    logger.info("Message sent to chat %d/%d.", index, total)
                else:
                    logger.warning(
                        "Skipped chat %d/%d (%s): %s",
                        index,
                        total,
                        result.category.value,
                        result.error,
                    )

                is_last = index == total
                if not is_last and not self.stop_event.is_set():
                    delay = self._random_chat_delay()
                    logger.debug("Waiting %.1fs before next chat.", delay)
                    await cancellable_sleep(delay, self.stop_event)

            logger.info(
                "=== Scheduler cycle #%d complete (sent %d/%d) ===",
                cycle_number,
                sent_count,
                total,
            )

            if self.stop_event.is_set():
                logger.info("Stop requested; exiting scheduler loop.")
                break

            await self._sleep_cycle()

    def _random_chat_delay(self) -> float:
        """Return a random delay (seconds) between chat posts."""
        return random.uniform(self.settings.chat_delay_min, self.settings.chat_delay_max)

    async def _sleep_cycle(self) -> None:
        """Sleep a random delay (minutes) between cycles."""
        low, high = self.settings.cycle_delay_seconds_bounds()
        delay = random.uniform(low, high)
        logger.info("Sleeping %.1fs (%.1f min) before next cycle.", delay, delay / 60)
        await cancellable_sleep(delay, self.stop_event)
