"""Application entrypoint.

Parses minimal CLI options, wires together configuration, logging, the
Telegram client and the scheduler, and manages the lifecycle (startup,
graceful shutdown on SIGINT/SIGTERM).
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from asyncio import Event
from typing import Optional

from config import ConfigError, load_settings
from logger import logger, setup_logging
from scheduler import Scheduler
from telegram_client import ClientManager, FatalAuthError


class Application:
    """Top-level composition root and lifecycle manager."""

    def __init__(self, settings) -> None:
        self.settings = settings
        self.stop_event: Event = Event()
        self.manager = ClientManager(settings)
        self.scheduler = Scheduler(self.manager, settings, self.stop_event)
        self._scheduler_task: Optional[asyncio.Task] = None

    async def startup(self) -> None:
        """Connect, authenticate and resolve chats."""
        logger.info("Application startup.")
        await self.manager.connect()
        await self.manager.authenticate()
        await self.manager.resolve_chats()
        logger.info("Startup complete. Beginning scheduler.")

    async def run(self) -> None:
        """Run the scheduler until shutdown is requested."""
        self._scheduler_task = asyncio.create_task(self.scheduler.run())
        try:
            await self._scheduler_task
        except asyncio.CancelledError:
            pass

    async def shutdown(self) -> None:
        """Gracefully stop the scheduler and disconnect."""
        logger.info("Shutdown requested; draining scheduler...")
        self.stop_event.set()
        if self._scheduler_task is not None:
            try:
                await asyncio.wait_for(self._scheduler_task, timeout=120)
            except asyncio.TimeoutError:
                self._scheduler_task.cancel()
        await self.manager.disconnect()
        logger.info("Application stopped.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Telegram freelance auto-poster.")
    parser.add_argument(
        "--log-level",
        default=None,
        help="Override LOG_LEVEL (DEBUG/INFO/WARNING/ERROR/CRITICAL).",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration error:\n{exc}", file=sys.stderr)
        sys.exit(1)

    if args.log_level:
        settings.log_level = args.log_level.upper()

    setup_logging(settings.log_level)

    app = Application(settings)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, lambda: app.stop_event.set())
        except NotImplementedError:
            pass

    try:
        loop.run_until_complete(app.startup())
    except FatalAuthError as exc:
        logger.critical("Fatal authentication error: %s", exc)
        loop.run_until_complete(app.shutdown())
        sys.exit(1)

    try:
        loop.run_until_complete(app.run())
    except KeyboardInterrupt:
        pass
    finally:
        loop.run_until_complete(app.shutdown())
        loop.close()
        logger.info("Event loop closed.")


if __name__ == "__main__":
    main()
