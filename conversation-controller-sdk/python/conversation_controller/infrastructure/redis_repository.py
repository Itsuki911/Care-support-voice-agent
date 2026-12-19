"""Redis-backed and in-memory SessionRepository implementations (Design Section 5.1).

Uses Redis hash-tag keys `ccsdk:v1:{<session_id>}:<suffix>` so all keys for a
session land on the same Redis Cluster hash slot and can be updated atomically
via Lua scripts.
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
import secrets
import time
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from conversation_controller.errors import (
    LeaseAcquisitionError,
    RepositoryUnavailableError,
    StaleEpochError,
)
from conversation_controller.models.config import SDKConfig
from conversation_controller.models.session import (
    OwnerLease,
    SessionCheckpoint,
    SessionSnapshot,
)

REDIS_NAMESPACE = "ccsdk:v1"
DEFAULT_RETENTION_TTL_SECONDS = 86400  # 24h (Design Section 5.4)
_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")


def session_key(session_id: str, suffix: str) -> str:
    if not _SESSION_ID_RE.fullmatch(session_id):
        raise ValueError(f"Invalid session_id: {session_id!r}")
    return f"{REDIS_NAMESPACE}:{{{session_id}}}:{suffix}"


# KEYS[1] = owner key, KEYS[2] = epoch key
# ARGV[1] = worker_id, ARGV[2] = lease_token, ARGV[3] = lease_ttl_ms,
# ARGV[4] = epoch_retention_sec
_LUA_ACQUIRE_OWNER = """
if redis.call('EXISTS', KEYS[1]) == 1 then
    return {0, tonumber(redis.call('GET', KEYS[2]) or '0')}
end
local next_epoch = redis.call('INCR', KEYS[2])
redis.call('EXPIRE', KEYS[2], tonumber(ARGV[4]))
redis.call('HSET', KEYS[1],
    'worker_id', ARGV[1],
    'lease_token', ARGV[2],
    'owner_epoch', tostring(next_epoch)
)
redis.call('PEXPIRE', KEYS[1], tonumber(ARGV[3]))
return {1, next_epoch}
"""

# KEYS[1] = owner key
# ARGV[1] = worker_id, ARGV[2] = lease_token, ARGV[3] = owner_epoch, ARGV[4] = lease_ttl_ms
_LUA_RENEW_OWNER = """
if redis.call('EXISTS', KEYS[1]) == 0 then
    return 0
end
local w = redis.call('HGET', KEYS[1], 'worker_id')
local t = redis.call('HGET', KEYS[1], 'lease_token')
local e = redis.call('HGET', KEYS[1], 'owner_epoch')
if w == ARGV[1] and t == ARGV[2] and e == ARGV[3] then
    redis.call('PEXPIRE', KEYS[1], tonumber(ARGV[4]))
    return 1
end
return 0
"""

# KEYS[1] = owner key
# ARGV[1] = worker_id, ARGV[2] = lease_token, ARGV[3] = owner_epoch
_LUA_RELEASE_OWNER = """
if redis.call('EXISTS', KEYS[1]) == 0 then
    return 0
end
local w = redis.call('HGET', KEYS[1], 'worker_id')
local t = redis.call('HGET', KEYS[1], 'lease_token')
local e = redis.call('HGET', KEYS[1], 'owner_epoch')
if w == ARGV[1] and t == ARGV[2] and e == ARGV[3] then
    redis.call('DEL', KEYS[1])
    return 1
end
return 0
"""

# KEYS[1] = owner key, KEYS[2] = epoch key, KEYS[3] = target data key
# ARGV[1] = worker_id, ARGV[2] = lease_token, ARGV[3] = owner_epoch,
# ARGV[4] = payload_json, ARGV[5] = retention_ttl_sec
_LUA_FENCED_SET = """
local cur_epoch = tonumber(redis.call('GET', KEYS[2]) or '0')
local expected_epoch = tonumber(ARGV[3])
if cur_epoch ~= expected_epoch then
    return 0
end
local w = redis.call('HGET', KEYS[1], 'worker_id')
local t = redis.call('HGET', KEYS[1], 'lease_token')
local e = redis.call('HGET', KEYS[1], 'owner_epoch')
if w ~= ARGV[1] or t ~= ARGV[2] or e ~= ARGV[3] then
    return 0
end
redis.call('SET', KEYS[3], ARGV[4], 'EX', tonumber(ARGV[5]))
return 1
"""


class RedisSessionRepository:
    """Async Redis repository enforcing atomic epoch fencing via Lua scripts."""

    def __init__(
        self,
        redis_url: str,
        *,
        socket_timeout: float = 1.0,
        retention_ttl_seconds: int = DEFAULT_RETENTION_TTL_SECONDS,
    ) -> None:
        self._client = aioredis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=socket_timeout,
            socket_timeout=socket_timeout,
        )
        self._retention_ttl_seconds = retention_ttl_seconds
        self._acquire_script = self._client.register_script(_LUA_ACQUIRE_OWNER)
        self._renew_script = self._client.register_script(_LUA_RENEW_OWNER)
        self._release_script = self._client.register_script(_LUA_RELEASE_OWNER)
        self._fenced_set_script = self._client.register_script(_LUA_FENCED_SET)

    async def acquire_owner(
        self,
        session_id: str,
        worker_id: str,
        ttl_seconds: int,
        *,
        allow_takeover_if_expired: bool = True,
    ) -> OwnerLease:
        del allow_takeover_if_expired  # Expiration is enforced natively by Redis TTL
        owner_k = session_key(session_id, "owner")
        epoch_k = session_key(session_id, "epoch")
        token = secrets.token_hex(16)
        try:
            acquired, epoch = await self._acquire_script(
                keys=[owner_k, epoch_k],
                args=[worker_id, token, int(ttl_seconds * 1000), self._retention_ttl_seconds],
            )
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis acquire_owner failed: {exc}") from exc

        if int(acquired) != 1:
            raise LeaseAcquisitionError(
                f"Session {session_id!r} is currently owned (epoch={epoch})"
            )
        return OwnerLease(
            session_id=session_id,
            worker_id=worker_id,
            lease_token=token,
            owner_epoch=int(epoch),
            ttl_seconds=ttl_seconds,
        )

    async def renew_owner(self, lease: OwnerLease) -> bool:
        owner_k = session_key(lease.session_id, "owner")
        try:
            res = await self._renew_script(
                keys=[owner_k],
                args=[
                    lease.worker_id,
                    lease.lease_token,
                    str(lease.owner_epoch),
                    int(lease.ttl_seconds * 1000),
                ],
            )
            return int(res) == 1
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis renew_owner failed: {exc}") from exc

    async def release_owner(self, lease: OwnerLease) -> bool:
        owner_k = session_key(lease.session_id, "owner")
        try:
            res = await self._release_script(
                keys=[owner_k],
                args=[lease.worker_id, lease.lease_token, str(lease.owner_epoch)],
            )
            return int(res) == 1
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis release_owner failed: {exc}") from exc

    async def save_state(
        self,
        snapshot: SessionSnapshot,
        *,
        lease: OwnerLease,
        ttl_seconds: int | None = None,
    ) -> None:
        owner_k = session_key(snapshot.session_id, "owner")
        epoch_k = session_key(snapshot.session_id, "epoch")
        state_k = session_key(snapshot.session_id, "state")
        ttl = ttl_seconds or self._retention_ttl_seconds
        try:
            ok = await self._fenced_set_script(
                keys=[owner_k, epoch_k, state_k],
                args=[
                    lease.worker_id,
                    lease.lease_token,
                    str(lease.owner_epoch),
                    snapshot.model_dump_json(),
                    ttl,
                ],
            )
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis save_state failed: {exc}") from exc
        if int(ok) != 1:
            raise StaleEpochError(
                f"Stale lease/epoch for session {snapshot.session_id!r} (epoch={lease.owner_epoch})"
            )

    async def get_state(self, session_id: str) -> SessionSnapshot | None:
        state_k = session_key(session_id, "state")
        try:
            raw = await self._client.get(state_k)
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis get_state failed: {exc}") from exc
        if raw is None:
            return None
        return SessionSnapshot.model_validate_json(raw)

    async def save_config(
        self,
        session_id: str,
        config: SDKConfig,
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        config_k = session_key(session_id, "config")
        ttl = ttl_seconds or self._retention_ttl_seconds
        try:
            await self._client.set(config_k, config.model_dump_json(), ex=ttl)
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis save_config failed: {exc}") from exc

    async def get_config(self, session_id: str) -> SDKConfig | None:
        config_k = session_key(session_id, "config")
        try:
            raw = await self._client.get(config_k)
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis get_config failed: {exc}") from exc
        if raw is None:
            return None
        return SDKConfig.model_validate_json(raw)

    async def save_checkpoint(
        self,
        checkpoint: SessionCheckpoint,
        *,
        lease: OwnerLease,
        ttl_seconds: int | None = None,
    ) -> None:
        owner_k = session_key(checkpoint.session_id, "owner")
        epoch_k = session_key(checkpoint.session_id, "epoch")
        cp_k = session_key(checkpoint.session_id, "checkpoint")
        ttl = ttl_seconds or self._retention_ttl_seconds
        try:
            ok = await self._fenced_set_script(
                keys=[owner_k, epoch_k, cp_k],
                args=[
                    lease.worker_id,
                    lease.lease_token,
                    str(lease.owner_epoch),
                    checkpoint.model_dump_json(),
                    ttl,
                ],
            )
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis save_checkpoint failed: {exc}") from exc
        if int(ok) != 1:
            raise StaleEpochError(
                f"Stale lease/epoch for checkpoint {checkpoint.session_id!r} (epoch={lease.owner_epoch})"
            )

    async def get_checkpoint(self, session_id: str) -> SessionCheckpoint | None:
        cp_k = session_key(session_id, "checkpoint")
        try:
            raw = await self._client.get(cp_k)
        except RedisError as exc:
            raise RepositoryUnavailableError(f"Redis get_checkpoint failed: {exc}") from exc
        if raw is None:
            return None
        return SessionCheckpoint.model_validate_json(raw)

    async def health_check(self) -> bool:
        try:
            return bool(await self._client.ping())
        except RedisError:
            return False

    async def delete_session_keys(self, session_id: str) -> None:
        """Helper for test cleanup."""
        keys = [
            session_key(session_id, s)
            for s in ("owner", "epoch", "state", "config", "checkpoint")
        ]
        await self._client.delete(*keys)

    async def close(self) -> None:
        await self._client.aclose()


class InMemorySessionRepository:
    """In-memory SessionRepository implementing the exact same fencing contract for tests."""

    def __init__(self) -> None:
        self._owners: dict[str, tuple[OwnerLease, float]] = {}
        self._epochs: dict[str, int] = {}
        self._states: dict[str, SessionSnapshot] = {}
        self._configs: dict[str, SDKConfig] = {}
        self._checkpoints: dict[str, SessionCheckpoint] = {}
        self.simulate_outage: bool = False

    def _check_available(self) -> None:
        if self.simulate_outage:
            raise RepositoryUnavailableError("Simulated repository outage")

    def _purge_if_expired(self, session_id: str) -> None:
        entry = self._owners.get(session_id)
        if entry is not None and time.monotonic() >= entry[1]:
            del self._owners[session_id]

    def force_expire_lease(self, session_id: str) -> None:
        """Test helper to simulate worker lease expiration without waiting."""
        self._owners.pop(session_id, None)

    async def acquire_owner(
        self,
        session_id: str,
        worker_id: str,
        ttl_seconds: int,
        *,
        allow_takeover_if_expired: bool = True,
    ) -> OwnerLease:
        del allow_takeover_if_expired
        self._check_available()
        self._purge_if_expired(session_id)
        if session_id in self._owners:
            raise LeaseAcquisitionError(
                f"Session {session_id!r} is currently owned (epoch={self._epochs.get(session_id, 0)})"
            )
        next_epoch = self._epochs.get(session_id, 0) + 1
        self._epochs[session_id] = next_epoch
        lease = OwnerLease(
            session_id=session_id,
            worker_id=worker_id,
            lease_token=secrets.token_hex(16),
            owner_epoch=next_epoch,
            ttl_seconds=ttl_seconds,
            acquired_at=datetime.now(timezone.utc),
        )
        self._owners[session_id] = (lease, time.monotonic() + ttl_seconds)
        return lease

    def _assert_active_lease(self, lease: OwnerLease) -> None:
        self._purge_if_expired(lease.session_id)
        entry = self._owners.get(lease.session_id)
        cur_epoch = self._epochs.get(lease.session_id, 0)
        if entry is None or cur_epoch != lease.owner_epoch:
            raise StaleEpochError(
                f"Stale lease/epoch for session {lease.session_id!r} (epoch={lease.owner_epoch})"
            )
        active = entry[0]
        if (
            active.worker_id != lease.worker_id
            or active.lease_token != lease.lease_token
            or active.owner_epoch != lease.owner_epoch
        ):
            raise StaleEpochError(
                f"Lease mismatch for session {lease.session_id!r}"
            )

    async def renew_owner(self, lease: OwnerLease) -> bool:
        self._check_available()
        try:
            self._assert_active_lease(lease)
        except StaleEpochError:
            return False
        self._owners[lease.session_id] = (lease, time.monotonic() + lease.ttl_seconds)
        return True

    async def release_owner(self, lease: OwnerLease) -> bool:
        self._check_available()
        try:
            self._assert_active_lease(lease)
        except StaleEpochError:
            return False
        self._owners.pop(lease.session_id, None)
        return True

    async def save_state(
        self,
        snapshot: SessionSnapshot,
        *,
        lease: OwnerLease,
        ttl_seconds: int | None = None,
    ) -> None:
        del ttl_seconds
        self._check_available()
        self._assert_active_lease(lease)
        self._states[snapshot.session_id] = snapshot

    async def get_state(self, session_id: str) -> SessionSnapshot | None:
        self._check_available()
        return self._states.get(session_id)

    async def save_config(
        self,
        session_id: str,
        config: SDKConfig,
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        del ttl_seconds
        self._check_available()
        self._configs[session_id] = config

    async def get_config(self, session_id: str) -> SDKConfig | None:
        self._check_available()
        return self._configs.get(session_id)

    async def save_checkpoint(
        self,
        checkpoint: SessionCheckpoint,
        *,
        lease: OwnerLease,
        ttl_seconds: int | None = None,
    ) -> None:
        del ttl_seconds
        self._check_available()
        self._assert_active_lease(lease)
        self._checkpoints[checkpoint.session_id] = checkpoint

    async def get_checkpoint(self, session_id: str) -> SessionCheckpoint | None:
        self._check_available()
        return self._checkpoints.get(session_id)

    async def health_check(self) -> bool:
        return not self.simulate_outage

    async def close(self) -> None:
        return None
