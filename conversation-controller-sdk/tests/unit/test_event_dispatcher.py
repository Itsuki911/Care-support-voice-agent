"""Unit tests for SessionEventDispatcher deduplication, fencing, priority, and overload."""

from __future__ import annotations

import asyncio

from conversation_controller import (
    Event,
    EventType,
    PublishStatus,
    SessionEventDispatcher,
)


async def test_dispatcher_dedup_fencing_and_out_of_order():
    handled: list[str] = []

    async def reducer(ev: Event) -> None:
        handled.append(ev.event_id)

    disp = SessionEventDispatcher(
        session_id="sess-1",
        owner_epoch=2,
        generation_id=3,
        reducer=reducer,
    )
    disp.start()
    try:
        # 1) Normal event accepted
        e1 = Event(
            event_id="ev-1",
            event_type=EventType.USER_SPEECH_STARTED,
            session_id="sess-1",
            owner_epoch=2,
            generation_id=3,
            sequence=10,
            source="livekit",
        )
        r1 = disp.publish(e1)
        assert r1.status == PublishStatus.ACCEPTED
        assert r1.out_of_order is False

        # 2) Duplicate event_id ignored
        r_dup = disp.publish(e1)
        assert r_dup.status == PublishStatus.DUPLICATE_IGNORED
        assert disp.metrics.duplicates_ignored == 1

        # 3) Stale owner_epoch rejected
        e_stale_epoch = Event(
            event_id="ev-stale-epoch",
            event_type=EventType.USER_SPEECH_ENDED,
            session_id="sess-1",
            owner_epoch=1,
            generation_id=3,
            sequence=11,
            source="livekit",
        )
        assert disp.publish(e_stale_epoch).status == PublishStatus.STALE_EPOCH_REJECTED

        # 4) Stale generation_id rejected
        e_stale_gen = Event(
            event_id="ev-stale-gen",
            event_type=EventType.INFERENCE_COMPLETED,
            session_id="sess-1",
            owner_epoch=2,
            generation_id=2,
            sequence=12,
            source="llm",
        )
        assert disp.publish(e_stale_gen).status == PublishStatus.STALE_GENERATION_REJECTED

        # 5) Out-of-order sequence detected
        e_ooo = Event(
            event_id="ev-ooo",
            event_type=EventType.TRANSCRIPT_FINAL,
            session_id="sess-1",
            owner_epoch=2,
            generation_id=3,
            sequence=5,
            source="stt",
        )
        r_ooo = disp.publish(e_ooo)
        assert r_ooo.status == PublishStatus.ACCEPTED
        assert r_ooo.out_of_order is True
        assert disp.metrics.out_of_order_detected == 1

        await disp.flush()
        assert handled == ["ev-1", "ev-ooo"]
    finally:
        await disp.stop()


async def test_dispatcher_priority_order_and_critical_overflow_safety_halt():
    order: list[str] = []
    gate = asyncio.Event()

    async def reducer(ev: Event) -> None:
        await gate.wait()
        order.append(ev.event_id)

    disp = SessionEventDispatcher(
        session_id="sess-p",
        owner_epoch=1,
        generation_id=1,
        reducer=reducer,
        critical_capacity=1,
        realtime_capacity=2,
        background_capacity=2,
    )
    # Enqueue before starting worker so priority order is deterministic
    assert (
        disp.publish(
            Event(
                event_id="bg-1",
                event_type=EventType.USAGE_REPORTED,
                session_id="sess-p",
                owner_epoch=1,
                sequence=1,
                source="usage",
            )
        ).status
        == PublishStatus.ACCEPTED
    )
    assert (
        disp.publish(
            Event(
                event_id="rt-1",
                event_type=EventType.USER_SPEECH_STARTED,
                session_id="sess-p",
                owner_epoch=1,
                sequence=2,
                source="livekit",
            )
        ).status
        == PublishStatus.ACCEPTED
    )
    assert (
        disp.publish(
            Event(
                event_id="crit-1",
                event_type=EventType.LIMIT_EXCEEDED,
                session_id="sess-p",
                owner_epoch=1,
                sequence=3,
                source="guard",
            )
        ).status
        == PublishStatus.ACCEPTED
    )

    # Overflow critical queue -> immediate safety_halted=True
    r_overflow = disp.publish(
        Event(
            event_id="crit-overflow",
            event_type=EventType.LOOP_DETECTED,
            session_id="sess-p",
            owner_epoch=1,
            sequence=4,
            source="guard",
        )
    )
    assert r_overflow.status == PublishStatus.SAFETY_HALTED
    assert disp.safety_halted is True

    # Subsequent realtime events are blocked by safety halt gate
    r_blocked = disp.publish(
        Event(
            event_id="rt-blocked",
            event_type=EventType.USER_SPEECH_ENDED,
            session_id="sess-p",
            owner_epoch=1,
            sequence=5,
            source="livekit",
        )
    )
    assert r_blocked.status == PublishStatus.SAFETY_HALTED

    # Start worker and confirm CRITICAL -> REALTIME -> BACKGROUND order
    disp.start()
    gate.set()
    try:
        await disp.flush()
        assert order == ["crit-1", "rt-1", "bg-1"]
    finally:
        await disp.stop()
