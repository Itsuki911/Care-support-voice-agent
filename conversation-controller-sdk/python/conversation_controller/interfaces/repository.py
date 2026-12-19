"""Repository protocol for session state, ownership leases, config, and checkpoints."""

from __future__ import annotations

from typing import Protocol

from conversation_controller.models.config import SDKConfig
from conversation_controller.models.session import (
    OwnerLease,
    SessionCheckpoint,
    SessionSnapshot,
)


class SessionRepository(Protocol):
    async def acquire_owner(
        self,
        session_id: str,
        worker_id: str,
        ttl_seconds: int,
        *,
        allow_takeover_if_expired: bool = True,
    ) -> OwnerLease:
        """Atomically acquire session ownership, incrementing `owner_epoch`."""
        ...

    async def renew_owner(self, lease: OwnerLease) -> bool:
        """Extend lease TTL only if `(worker_id, lease_token, owner_epoch)` still matches."""
        ...

    async def release_owner(self, lease: OwnerLease) -> bool:
        """Release active ownership lock only if this lease still owns the session."""
        ...

    async def save_state(self, snapshot: SessionSnapshot, *, lease: OwnerLease, ttl_seconds: int | None = None) -> None:
        """Persist state atomically iff `lease.owner_epoch` is still the active epoch."""
        ...

    async def get_state(self, session_id: str) -> SessionSnapshot | None:
        ...

    async def save_config(self, session_id: str, config: SDKConfig, *, ttl_seconds: int | None = None) -> None:
        ...

    async def get_config(self, session_id: str) -> SDKConfig | None:
        ...

    async def save_checkpoint(
        self,
        checkpoint: SessionCheckpoint,
        *,
        lease: OwnerLease,
        ttl_seconds: int | None = None,
    ) -> None:
        ...

    async def get_checkpoint(self, session_id: str) -> SessionCheckpoint | None:
        ...

    async def health_check(self) -> bool:
        ...

    async def close(self) -> None:
        ...
