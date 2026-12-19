"""Failover and degraded-mode tests for ConversationControllerSDK."""

from __future__ import annotations

import os
import secrets

import pytest
import redis

from conversation_controller import (
    AgentState,
    ConversationControllerSDK,
    Event,
    EventType,
    InMemorySessionRepository,
    LeaseAcquisitionError,
    RecoveryRequest,
    RedisSessionRepository,
    SessionClosedError,
    SessionRequest,
    SessionStatus,
    StaticConfigProvider,
    UserState,
)

REDIS_URL = os.getenv("PHASE0_REDIS_URL", "redis://127.0.0.1:56379/0")


def _redis_available() -> bool:
    try:
        client = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=1)
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        return False


def _sample_config_provider() -> StaticConfigProvider:
    return StaticConfigProvider(
        {
            "care-voice-agent": {
                "schema_version": 1,
                "config_version": "v3",
                "agent_id": "care-voice-agent",
            }
        }
    )


@pytest.mark.skipif(not _redis_available(), reason="Local Redis not running on 127.0.0.1:56379")
async def test_worker_failover_recovery_and_stale_worker_fencing_on_real_redis():
    sid = f"failover-{secrets.token_hex(4)}"
    repo1 = RedisSessionRepository(REDIS_URL)
    repo2 = RedisSessionRepository(REDIS_URL)

    sdk1 = ConversationControllerSDK(
        repository=repo1,
        config_provider=_sample_config_provider(),
        worker_id="worker-1",
        lease_ttl_seconds=10,
        heartbeat_interval_seconds=0,
    )
    sdk2 = ConversationControllerSDK(
        repository=repo2,
        config_provider=_sample_config_provider(),
        worker_id="worker-2",
        lease_ttl_seconds=10,
        heartbeat_interval_seconds=0,
    )

    try:
        # 1) Worker-1 creates session and processes speech events
        h1 = await sdk1.create_session(
            SessionRequest(
                session_id=sid,
                agent_id="care-voice-agent",
                user_id="user-hanako",
                room_id="room-1",
            )
        )
        await h1.publish_event(
            Event(
                event_type=EventType.AGENT_SPEECH_STARTED,
                session_id=sid,
                owner_epoch=h1.lease.owner_epoch,
                generation_id=1,
                sequence=1,
                source="livekit",
            )
        )
        await h1.publish_event(
            Event(
                event_type=EventType.USER_SPEECH_STARTED,
                session_id=sid,
                owner_epoch=h1.lease.owner_epoch,
                generation_id=1,
                sequence=2,
                source="livekit",
            )
        )
        await h1.flush()
        s1 = await h1.get_state()
        assert s1.user_state == UserState.SPEAKING
        assert s1.agent_state == AgentState.INTERRUPTED
        assert s1.owner_epoch == 1

        # 2) While Worker-1 holds active lease, Worker-2 cannot steal ownership
        with pytest.raises(LeaseAcquisitionError):
            await sdk2.recover_session(RecoveryRequest(session_id=sid))

        # 3) Simulate Worker-1 lease expiration by releasing only the owner lock
        assert await repo1.release_owner(h1.lease) is True

        # 4) Worker-2 recovers the logical session with epoch=2 and generation_id=2
        h2 = await sdk2.recover_session(RecoveryRequest(session_id=sid, room_id="room-1"))
        s2 = await h2.get_state()
        assert s2.owner_epoch == 2
        assert s2.generation_id == 2
        assert s2.recovery_count == 1
        assert s2.config_version == "v3"
        assert s2.worker_id == "worker-2"

        # 5) Stale Worker-1 tries to process a late event -> rejected by Redis fence,
        # Worker-1 transitions locally to FAILED + safety_halted without corrupting Redis
        await h1.publish_event(
            Event(
                event_type=EventType.USER_SPEECH_ENDED,
                session_id=sid,
                owner_epoch=1,
                generation_id=1,
                sequence=3,
                source="livekit",
            )
        )
        await h1.flush()
        stale_state = await h1.get_state()
        assert stale_state.status == SessionStatus.FAILED
        assert stale_state.safety_halted is True

        # Authoritative Redis state still belongs to Worker-2 (epoch=2)
        authoritative = await repo2.get_state(sid)
        assert authoritative is not None
        assert authoritative.worker_id == "worker-2"
        assert authoritative.owner_epoch == 2

        # 6) Idempotent close on Worker-2
        await h2.close("completed")
        await h2.close("completed_again")
        with pytest.raises(SessionClosedError):
            await h2.publish_event(
                Event(
                    event_type=EventType.USER_SPEECH_ENDED,
                    session_id=sid,
                    owner_epoch=2,
                    sequence=4,
                    source="livekit",
                )
            )
    finally:
        await sdk1.shutdown()
        await sdk2.shutdown()
        cleanup_repo = RedisSessionRepository(REDIS_URL)
        try:
            await cleanup_repo.delete_session_keys(sid)
        finally:
            await cleanup_repo.close()


async def test_redis_outage_triggers_degraded_mode_and_halts_custom_actions():
    repo = InMemorySessionRepository()
    sdk = ConversationControllerSDK(
        repository=repo,
        config_provider=_sample_config_provider(),
        worker_id="worker-degrade",
        heartbeat_interval_seconds=0,
    )
    try:
        handle = await sdk.create_session(
            SessionRequest(
                session_id="sess-degrade",
                agent_id="care-voice-agent",
                user_id="user-1",
            )
        )
        # Simulate Redis outage (Design D08)
        repo.simulate_outage = True
        await handle.publish_event(
            Event(
                event_type=EventType.USER_SPEECH_STARTED,
                session_id="sess-degrade",
                owner_epoch=1,
                generation_id=1,
                sequence=1,
                source="livekit",
            )
        )
        await handle.flush()
        snap = await handle.get_state()
        assert snap.status == SessionStatus.DEGRADED
        assert snap.safety_halted is True
    finally:
        repo.simulate_outage = False
        await sdk.shutdown()
