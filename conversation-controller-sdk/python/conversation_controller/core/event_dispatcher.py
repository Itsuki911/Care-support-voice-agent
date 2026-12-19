"""Per-session priority-bounded EventDispatcher with single state reducer (Design Section 4.1)."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from conversation_controller.models.events import (
    Event,
    EventPriority,
    EventType,
    PublishResult,
    PublishStatus,
)

EventReducer = Callable[[Event], Awaitable[None]]


@dataclass
class DispatcherMetrics:
    accepted: int = 0
    processed: int = 0
    duplicates_ignored: int = 0
    stale_epoch_rejected: int = 0
    stale_generation_rejected: int = 0
    out_of_order_detected: int = 0
    dropped_overload: int = 0
    safety_halt_triggered: int = 0


class SessionEventDispatcher:
    """Bounded priority queues + single serialized reducer per session.

    Guarantees:
    - Deduplicates by `event_id` within a bounded window.
    - Rejects stale `owner_epoch` and stale `generation_id`.
    - Detects out-of-order `sequence` numbers.
    - Processes queues strictly in order: CRITICAL -> REALTIME -> BACKGROUND.
    - If the CRITICAL queue overflows, immediately raises `safety_halted=True`.
    """

    def __init__(
        self,
        *,
        session_id: str,
        owner_epoch: int,
        generation_id: int,
        reducer: EventReducer,
        critical_capacity: int = 64,
        realtime_capacity: int = 256,
        background_capacity: int = 256,
        dedup_window: int = 2048,
    ) -> None:
        self._session_id = session_id
        self._owner_epoch = owner_epoch
        self._generation_id = generation_id
        self._reducer = reducer

        self._critical: asyncio.Queue[Event] = asyncio.Queue(maxsize=critical_capacity)
        self._realtime: asyncio.Queue[Event] = asyncio.Queue(maxsize=realtime_capacity)
        self._background: asyncio.Queue[Event] = asyncio.Queue(maxsize=background_capacity)
        self._wakeup = asyncio.Event()

        self._seen_order: deque[str] = deque()
        self._seen_ids: set[str] = set()
        self._dedup_window = dedup_window

        self._last_sequence: int = -1
        self._safety_halted: bool = False
        self._stopped: bool = False
        self._worker_task: asyncio.Task[None] | None = None
        self.metrics = DispatcherMetrics()

    @property
    def safety_halted(self) -> bool:
        return self._safety_halted

    @property
    def last_sequence(self) -> int:
        return self._last_sequence

    def update_fencing(self, *, owner_epoch: int | None = None, generation_id: int | None = None) -> None:
        if owner_epoch is not None and owner_epoch > self._owner_epoch:
            self._owner_epoch = owner_epoch
        if generation_id is not None and generation_id > self._generation_id:
            self._generation_id = generation_id

    def start(self) -> None:
        if self._worker_task is None:
            self._worker_task = asyncio.create_task(
                self._run_loop(), name=f"ccsdk:dispatcher:{self._session_id}"
            )

    async def stop(self, *, drain: bool = True, timeout: float = 2.0) -> None:
        self._stopped = True
        self._wakeup.set()
        if self._worker_task is None:
            return
        if drain:
            try:
                await asyncio.wait_for(self._worker_task, timeout=timeout)
            except asyncio.TimeoutError:
                self._worker_task.cancel()
                await asyncio.gather(self._worker_task, return_exceptions=True)
        else:
            self._worker_task.cancel()
            await asyncio.gather(self._worker_task, return_exceptions=True)
        self._worker_task = None

    def _remember_event_id(self, event_id: str) -> bool:
        if event_id in self._seen_ids:
            return False
        self._seen_ids.add(event_id)
        self._seen_order.append(event_id)
        if len(self._seen_order) > self._dedup_window:
            evicted = self._seen_order.popleft()
            self._seen_ids.discard(evicted)
        return True

    def publish(self, event: Event) -> PublishResult:
        """Validate, deduplicate, and enqueue an event without blocking the caller."""
        if event.session_id != self._session_id:
            return PublishResult(
                event_id=event.event_id,
                status=PublishStatus.STALE_EPOCH_REJECTED,
                reason="session_id_mismatch",
            )

        if event.owner_epoch < self._owner_epoch:
            self.metrics.stale_epoch_rejected += 1
            return PublishResult(
                event_id=event.event_id,
                status=PublishStatus.STALE_EPOCH_REJECTED,
                reason=f"event epoch {event.owner_epoch} < current {self._owner_epoch}",
            )

        if event.generation_id is not None and event.generation_id < self._generation_id:
            self.metrics.stale_generation_rejected += 1
            return PublishResult(
                event_id=event.event_id,
                status=PublishStatus.STALE_GENERATION_REJECTED,
                reason=f"event generation {event.generation_id} < current {self._generation_id}",
            )

        if not self._remember_event_id(event.event_id):
            self.metrics.duplicates_ignored += 1
            return PublishResult(
                event_id=event.event_id,
                status=PublishStatus.DUPLICATE_IGNORED,
            )

        out_of_order = event.sequence <= self._last_sequence
        if out_of_order:
            self.metrics.out_of_order_detected += 1
        else:
            self._last_sequence = event.sequence

        if self._safety_halted and event.priority != EventPriority.CRITICAL:
            return PublishResult(
                event_id=event.event_id,
                status=PublishStatus.SAFETY_HALTED,
                out_of_order=out_of_order,
                reason="execution_gate_closed",
            )

        target_queue = self._queue_for(event.priority)
        try:
            target_queue.put_nowait(event)
        except asyncio.QueueFull:
            if event.priority == EventPriority.CRITICAL:
                # Design 4.1: Critical queue overflow immediately raises safety halt flag
                self._safety_halted = True
                self.metrics.safety_halt_triggered += 1
                self.metrics.dropped_overload += 1
                return PublishResult(
                    event_id=event.event_id,
                    status=PublishStatus.SAFETY_HALTED,
                    out_of_order=out_of_order,
                    reason="critical_queue_overflow",
                )
            self.metrics.dropped_overload += 1
            return PublishResult(
                event_id=event.event_id,
                status=PublishStatus.DROPPED_OVERLOAD,
                out_of_order=out_of_order,
                reason=f"{event.priority.value}_queue_full",
            )

        self.metrics.accepted += 1
        self._wakeup.set()
        return PublishResult(
            event_id=event.event_id,
            status=PublishStatus.ACCEPTED,
            out_of_order=out_of_order,
        )

    def _queue_for(self, priority: EventPriority) -> asyncio.Queue[Event]:
        if priority == EventPriority.CRITICAL:
            return self._critical
        if priority == EventPriority.BACKGROUND:
            return self._background
        return self._realtime

    def _pop_next_event(self) -> Event | None:
        for q in (self._critical, self._realtime, self._background):
            if not q.empty():
                return q.get_nowait()
        return None

    async def _run_loop(self) -> None:
        while True:
            event = self._pop_next_event()
            if event is not None:
                await self._reducer(event)
                self.metrics.processed += 1
                continue

            if self._stopped:
                break

            self._wakeup.clear()
            # Re-check after clearing wakeup to avoid missed signals
            if self._pop_next_event() is not None:
                self._wakeup.set()
                continue
            await self._wakeup.wait()

    async def flush(self, *, timeout: float = 2.0) -> None:
        """Wait until all currently queued events have been processed."""
        deadline = asyncio.get_running_loop().time() + timeout
        while (
            not self._critical.empty()
            or not self._realtime.empty()
            or not self._background.empty()
            or self.metrics.processed < self.metrics.accepted
        ):
            if asyncio.get_running_loop().time() >= deadline:
                raise asyncio.TimeoutError("EventDispatcher flush timed out")
            await asyncio.sleep(0.005)
