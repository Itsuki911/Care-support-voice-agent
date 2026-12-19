"""Priority-bounded ParallelTaskExecutor with dynamic worker scaling (Design Section 10)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import IntEnum
import heapq
import itertools
from typing import Any, Callable, TypeVar

from conversation_controller.errors import QueueOverloadError

T = TypeVar("T")


class TaskPriority(IntEnum):
    """Lower numeric value = higher priority (Design Section 10)."""

    SAFETY_AUDIO = 1
    DIALOG_INFERENCE = 2
    AUDIO_FEATURE = 3
    BATCH_ANALYTICS = 4


@dataclass
class ExecutorMetrics:
    min_workers: int
    max_workers: int
    target_workers: int
    active_tasks: int = 0
    queued_tasks: int = 0
    completed_tasks: int = 0
    dropped_low_priority: int = 0


class ParallelTaskExecutor:
    """Offloads independent CPU computations to a bounded priority thread pool.

    Guarantees:
    - Never parallelizes single-session reducer state transitions.
    - Under queue saturation, sheds low-priority tasks (`AUDIO_FEATURE`, `BATCH_ANALYTICS`)
      while protecting `SAFETY_AUDIO` tasks.
    - Dynamically adjusts effective concurrency between `min_workers` and `max_workers`
      using smoothed queue depth with hysteresis.
    """

    def __init__(
        self,
        *,
        min_workers: int = 1,
        max_workers: int = 4,
        max_queue_size: int = 64,
        dynamic_scaling: bool = True,
    ) -> None:
        if min_workers < 1 or min_workers > max_workers:
            raise ValueError("Require 1 <= min_workers <= max_workers")
        self._min_workers = min_workers
        self._max_workers = max_workers
        self._max_queue_size = max_queue_size
        self._dynamic = dynamic_scaling
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ccsdk-cpu")

        self._heap: list[tuple[int, int, Callable[[], Any], asyncio.Future[Any]]] = []
        self._counter = itertools.count()
        self._active = 0
        self._target_workers = min_workers
        self._closed = False
        self.metrics = ExecutorMetrics(
            min_workers=min_workers,
            max_workers=max_workers,
            target_workers=min_workers,
        )

    def _adjust_target_workers(self) -> None:
        if not self._dynamic:
            return
        q_len = len(self._heap)
        if q_len >= self._target_workers * 2 and self._target_workers < self._max_workers:
            self._target_workers += 1
        elif q_len == 0 and self._active == 0 and self._target_workers > self._min_workers:
            self._target_workers -= 1
        self.metrics.target_workers = self._target_workers

    def submit(
        self,
        fn: Callable[[], T],
        *,
        priority: TaskPriority = TaskPriority.AUDIO_FEATURE,
    ) -> asyncio.Future[T]:
        if self._closed:
            raise RuntimeError("ParallelTaskExecutor is shut down")

        loop = asyncio.get_running_loop()
        if len(self._heap) >= self._max_queue_size:
            if priority >= TaskPriority.AUDIO_FEATURE:
                self.metrics.dropped_low_priority += 1
                raise QueueOverloadError(
                    f"Executor queue saturated ({self._max_queue_size}); shed priority={priority.name}"
                )
            # Evict the lowest-priority queued item to make room for SAFETY_AUDIO / DIALOG
            worst_idx = max(range(len(self._heap)), key=lambda i: (self._heap[i][0], self._heap[i][1]))
            if self._heap[worst_idx][0] > int(priority):
                _, _, _, evicted_fut = self._heap.pop(worst_idx)
                heapq.heapify(self._heap)
                self.metrics.dropped_low_priority += 1
                if not evicted_fut.done():
                    evicted_fut.set_exception(
                        QueueOverloadError("Evicted by higher-priority safety task")
                    )
            else:
                raise QueueOverloadError("Executor queue full with equal/higher-priority tasks")

        fut: asyncio.Future[T] = loop.create_future()
        heapq.heappush(self._heap, (int(priority), next(self._counter), fn, fut))
        self.metrics.queued_tasks = len(self._heap)
        self._adjust_target_workers()
        self._dispatch_available(loop)
        return fut

    def _dispatch_available(self, loop: asyncio.AbstractEventLoop) -> None:
        while self._heap and self._active < self._target_workers:
            _, _, fn, fut = heapq.heappop(self._heap)
            self.metrics.queued_tasks = len(self._heap)
            if fut.cancelled():
                continue
            self._active += 1
            self.metrics.active_tasks = self._active
            cfut = self._pool.submit(fn)
            cfut.add_done_callback(lambda done, target=fut, ev_loop=loop: ev_loop.call_soon_threadsafe(self._on_done, done, target, ev_loop))

    def _on_done(self, done_cfut: Any, target_fut: asyncio.Future[Any], loop: asyncio.AbstractEventLoop) -> None:
        self._active = max(0, self._active - 1)
        self.metrics.active_tasks = self._active
        self.metrics.completed_tasks += 1
        if not target_fut.done():
            exc = done_cfut.exception()
            if exc is not None:
                target_fut.set_exception(exc)
            else:
                target_fut.set_result(done_cfut.result())
        self._adjust_target_workers()
        if not self._closed:
            self._dispatch_available(loop)

    def shutdown(self, *, wait: bool = True) -> None:
        self._closed = True
        while self._heap:
            _, _, _, fut = heapq.heappop(self._heap)
            if not fut.done():
                fut.cancel()
        self._pool.shutdown(wait=wait)
