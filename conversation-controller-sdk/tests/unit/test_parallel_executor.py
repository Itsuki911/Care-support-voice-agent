"""Unit and overload tests for ParallelTaskExecutor priority scheduling and shedding."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from conversation_controller import (
    ParallelTaskExecutor,
    QueueOverloadError,
    TaskPriority,
)


async def test_executor_priority_order_and_overload_shedding():
    gate = threading.Event()
    exec_order: list[str] = []

    def blocking_first() -> str:
        gate.wait(timeout=2.0)
        exec_order.append("first")
        return "first"

    def record(label: str) -> str:
        exec_order.append(label)
        return label

    # Fixed 1 worker, max_queue_size=2 to test deterministic queue saturation & eviction
    ex = ParallelTaskExecutor(min_workers=1, max_workers=1, max_queue_size=2, dynamic_scaling=False)
    try:
        f_first = ex.submit(blocking_first, priority=TaskPriority.DIALOG_INFERENCE)
        # Queue now has 0 items, 1 active -> enqueue 2 low-priority items to saturate queue
        f_low1 = ex.submit(lambda: record("batch-1"), priority=TaskPriority.BATCH_ANALYTICS)
        f_low2 = ex.submit(lambda: record("batch-2"), priority=TaskPriority.BATCH_ANALYTICS)

        # Additional low-priority task is immediately shed
        with pytest.raises(QueueOverloadError):
            ex.submit(lambda: record("batch-3"), priority=TaskPriority.BATCH_ANALYTICS)

        # High-priority SAFETY_AUDIO task evicts a low-priority queued task instead of failing
        f_safety = ex.submit(lambda: record("safety"), priority=TaskPriority.SAFETY_AUDIO)
        assert ex.metrics.dropped_low_priority >= 2

        gate.set()
        assert await f_first == "first"
        assert await f_safety == "safety"
        # One of the low-priority futures was evicted with QueueOverloadError
        results = await asyncio.gather(f_low1, f_low2, return_exceptions=True)
        assert any(isinstance(r, QueueOverloadError) for r in results)
        # Safety ran before any remaining batch task
        assert exec_order.index("safety") == 1
    finally:
        ex.shutdown(wait=True)


async def test_executor_dynamic_scaling_up_under_load():
    ex = ParallelTaskExecutor(min_workers=1, max_workers=4, max_queue_size=16, dynamic_scaling=True)
    try:
        futs = [
            ex.submit(lambda i=i: (time.sleep(0.01), i)[1], priority=TaskPriority.AUDIO_FEATURE)
            for i in range(6)
        ]
        assert ex.metrics.target_workers >= 2
        vals = await asyncio.gather(*futs)
        assert vals == list(range(6))
        assert ex.metrics.completed_tasks == 6
    finally:
        ex.shutdown(wait=True)
