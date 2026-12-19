"""Per-session asyncio task tracker with bounded graceful cancellation."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
import logging
from typing import Any

logger = logging.getLogger("conversation_controller.task_manager")


class SessionTaskManager:
    """Tracks background/async tasks owned by a single session."""

    def __init__(self, session_id: str) -> None:
        self._session_id = session_id
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closed = False

    def spawn(self, coro: Coroutine[Any, Any, Any], *, name: str | None = None) -> asyncio.Task[Any]:
        if self._closed:
            coro.close()
            raise RuntimeError(f"TaskManager for session {self._session_id!r} is closed")
        task = asyncio.create_task(coro, name=name or f"ccsdk:{self._session_id}")
        self._tasks.add(task)
        task.add_done_callback(self._on_done)
        return task

    def _on_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.warning(
                "Session task %s failed in session %s: %s",
                task.get_name(),
                self._session_id,
                exc,
            )

    @property
    def active_count(self) -> int:
        return len(self._tasks)

    async def cancel_all(self, *, timeout: float = 2.0) -> None:
        self._closed = True
        pending = list(self._tasks)
        if not pending:
            return
        for task in pending:
            task.cancel()
        await asyncio.wait(pending, timeout=timeout)
        self._tasks.clear()
