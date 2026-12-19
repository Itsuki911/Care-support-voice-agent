"""Contract tests ensuring InMemorySessionRepository and RedisSessionRepository behave identically."""

from __future__ import annotations

import os
import secrets

import pytest
import redis

from conversation_controller import (
    InMemorySessionRepository,
    LeaseAcquisitionError,
    RedisSessionRepository,
    SDKConfig,
    SessionCheckpoint,
    SessionSnapshot,
    SessionStatus,
    StaleEpochError,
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


async def _run_repository_contract(repo) -> None:
    sid = f"contract-{secrets.token_hex(4)}"
    cfg = SDKConfig(config_version="v1", agent_id="care-voice-agent")
    try:
        assert await repo.health_check() is True

        # 1) Worker-1 acquires lease (epoch=1)
        lease1 = await repo.acquire_owner(sid, "worker-1", ttl_seconds=10)
        assert lease1.owner_epoch == 1

        # 2) Worker-2 cannot steal active lease
        with pytest.raises(LeaseAcquisitionError):
            await repo.acquire_owner(sid, "worker-2", ttl_seconds=10)

        # 3) Worker-1 renews lease and saves config/state/checkpoint
        assert await repo.renew_owner(lease1) is True
        await repo.save_config(sid, cfg)
        snap1 = SessionSnapshot(
            session_id=sid,
            agent_id="care-voice-agent",
            user_id="user-1",
            status=SessionStatus.ACTIVE,
            worker_id="worker-1",
            owner_epoch=lease1.owner_epoch,
            generation_id=1,
            revision=1,
            config_version=cfg.config_version,
            config_hash=cfg.config_hash(),
        )
        await repo.save_state(snap1, lease=lease1)
        cp1 = SessionCheckpoint(
            session_id=sid,
            owner_epoch=lease1.owner_epoch,
            generation_id=1,
            revision=1,
            config_version=cfg.config_version,
            confirmed_turns=[{"turn_id": "t1"}],
        )
        await repo.save_checkpoint(cp1, lease=lease1)

        assert (await repo.get_config(sid)).config_hash() == cfg.config_hash()
        assert (await repo.get_state(sid)).revision == 1
        assert (await repo.get_checkpoint(sid)).confirmed_turns == [{"turn_id": "t1"}]

        # 4) Worker-1 releases lease -> Worker-2 acquires with epoch=2
        assert await repo.release_owner(lease1) is True
        lease2 = await repo.acquire_owner(sid, "worker-2", ttl_seconds=10)
        assert lease2.owner_epoch == 2

        # 5) Stale lease1 is rejected on renew, release, save_state, save_checkpoint
        assert await repo.renew_owner(lease1) is False
        assert await repo.release_owner(lease1) is False
        with pytest.raises(StaleEpochError):
            await repo.save_state(snap1, lease=lease1)
        with pytest.raises(StaleEpochError):
            await repo.save_checkpoint(cp1, lease=lease1)

        # 6) Worker-2 with epoch=2 succeeds
        snap2 = snap1.model_copy(
            update={"worker_id": "worker-2", "owner_epoch": lease2.owner_epoch, "revision": 2}
        )
        await repo.save_state(snap2, lease=lease2)
        assert (await repo.get_state(sid)).owner_epoch == 2
        assert await repo.release_owner(lease2) is True
    finally:
        if isinstance(repo, RedisSessionRepository):
            await repo.delete_session_keys(sid)
        await repo.close()


async def test_inmemory_repository_contract():
    await _run_repository_contract(InMemorySessionRepository())


@pytest.mark.skipif(not _redis_available(), reason="Local Redis not running on 127.0.0.1:56379")
async def test_redis_repository_contract():
    await _run_repository_contract(RedisSessionRepository(REDIS_URL))
