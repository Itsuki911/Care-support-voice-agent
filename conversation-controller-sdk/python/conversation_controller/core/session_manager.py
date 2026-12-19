"""Session lifecycle, state reducer, heartbeat, degraded mode, and worker recovery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import uuid

from conversation_controller.core.config_manager import ConfigManager
from conversation_controller.core.event_dispatcher import SessionEventDispatcher
from conversation_controller.core.task_manager import SessionTaskManager
from conversation_controller.errors import (
    RepositoryUnavailableError,
    SessionClosedError,
    SessionNotFoundError,
    StaleEpochError,
)
from conversation_controller.interfaces.repository import SessionRepository
from conversation_controller.models.config import SDKConfig
from conversation_controller.models.events import (
    Event,
    EventType,
    PublishResult,
    PublishStatus,
)
from conversation_controller.models.session import (
    AgentState,
    OwnerLease,
    RecoveryRequest,
    SessionCheckpoint,
    SessionRequest,
    SessionSnapshot,
    SessionStatus,
    UserState,
)

logger = logging.getLogger("conversation_controller.session_manager")


class SessionHandle:
    """Active handle for a single logical conversation session (Design Section 3.2)."""

    def __init__(
        self,
        *,
        snapshot: SessionSnapshot,
        config: SDKConfig,
        lease: OwnerLease,
        repository: SessionRepository,
        heartbeat_interval_seconds: float = 5.0,
    ) -> None:
        self._snapshot = snapshot
        self._config = config
        self._lease = lease
        self._repository = repository
        self._heartbeat_interval = heartbeat_interval_seconds
        self._closed = False
        self._close_lock = asyncio.Lock()
        self._tasks = SessionTaskManager(snapshot.session_id)
        self._dispatcher = SessionEventDispatcher(
            session_id=snapshot.session_id,
            owner_epoch=lease.owner_epoch,
            generation_id=snapshot.generation_id,
            reducer=self._reduce_event,
        )
        self._dispatcher.start()
        if heartbeat_interval_seconds > 0:
            self._tasks.spawn(
                self._heartbeat_loop(),
                name=f"ccsdk:heartbeat:{snapshot.session_id}",
            )

    @property
    def session_id(self) -> str:
        return self._snapshot.session_id

    @property
    def config(self) -> SDKConfig:
        return self._config

    @property
    def lease(self) -> OwnerLease:
        return self._lease

    @property
    def dispatcher(self) -> SessionEventDispatcher:
        return self._dispatcher

    async def get_state(self) -> SessionSnapshot:
        return self._snapshot

    async def publish_event(self, event: Event) -> PublishResult:
        if self._closed:
            raise SessionClosedError(f"Session {self.session_id!r} is closed")
        return self._dispatcher.publish(event)

    async def flush(self, *, timeout: float = 2.0) -> None:
        await self._dispatcher.flush(timeout=timeout)

    async def save_checkpoint(
        self,
        *,
        confirmed_turns: list[dict] | None = None,
        adaptation_profile: dict | None = None,
        pending_tool_ids: list[str] | None = None,
    ) -> SessionCheckpoint:
        cp = SessionCheckpoint(
            session_id=self.session_id,
            owner_epoch=self._lease.owner_epoch,
            generation_id=self._snapshot.generation_id,
            revision=self._snapshot.revision,
            config_version=self._config.config_version,
            confirmed_turns=list(confirmed_turns or []),
            adaptation_profile=dict(adaptation_profile or {}),
            pending_tool_ids=list(pending_tool_ids or []),
        )
        await self._repository.save_checkpoint(cp, lease=self._lease)
        return cp

    async def _reduce_event(self, event: Event) -> None:
        user_state = self._snapshot.user_state
        agent_state = self._snapshot.agent_state
        status = self._snapshot.status
        safety_halted = self._snapshot.safety_halted or self._dispatcher.safety_halted
        turn_id = event.turn_id or self._snapshot.turn_id
        generation_id = self._snapshot.generation_id

        if event.event_type == EventType.USER_SPEECH_STARTED:
            user_state = UserState.SPEAKING
            if agent_state == AgentState.SPEAKING:
                agent_state = AgentState.INTERRUPTED
        elif event.event_type == EventType.USER_SPEECH_ENDED:
            user_state = UserState.IDLE
        elif event.event_type == EventType.AGENT_SPEECH_STARTED:
            agent_state = AgentState.SPEAKING
        elif event.event_type == EventType.AGENT_SPEECH_ENDED:
            agent_state = AgentState.IDLE
        elif event.event_type == EventType.INFERENCE_STARTED:
            agent_state = AgentState.THINKING
            if event.generation_id is not None and event.generation_id > generation_id:
                generation_id = event.generation_id
                self._dispatcher.update_fencing(generation_id=generation_id)
        elif event.event_type in (
            EventType.LIMIT_EXCEEDED,
            EventType.LOOP_DETECTED,
            EventType.LEASE_LOST,
        ):
            safety_halted = True

        next_snapshot = self._snapshot.model_copy(
            update={
                "status": status,
                "user_state": user_state,
                "agent_state": agent_state,
                "turn_id": turn_id,
                "generation_id": generation_id,
                "revision": self._snapshot.revision + 1,
                "last_sequence": max(self._snapshot.last_sequence, event.sequence),
                "safety_halted": safety_halted,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        await self._persist_snapshot(next_snapshot)

    async def _persist_snapshot(self, next_snapshot: SessionSnapshot) -> None:
        try:
            await self._repository.save_state(next_snapshot, lease=self._lease)
            self._snapshot = next_snapshot
        except StaleEpochError:
            # Ownership was taken over by another worker -> immediately halt local actions
            logger.warning(
                "Session %s lost ownership (epoch=%d); halting local controller",
                self.session_id,
                self._lease.owner_epoch,
            )
            self._snapshot = next_snapshot.model_copy(
                update={
                    "status": SessionStatus.FAILED,
                    "safety_halted": True,
                    "updated_at": datetime.now(timezone.utc),
                }
            )
        except RepositoryUnavailableError:
            # Design D08: Redis outage -> DEGRADED, halt custom actions & external ops
            logger.warning(
                "Repository unavailable for session %s; entering DEGRADED mode",
                self.session_id,
            )
            self._snapshot = next_snapshot.model_copy(
                update={
                    "status": SessionStatus.DEGRADED,
                    "safety_halted": True,
                    "updated_at": datetime.now(timezone.utc),
                }
            )

    async def _heartbeat_loop(self) -> None:
        try:
            while not self._closed:
                await asyncio.sleep(self._heartbeat_interval)
                if self._closed:
                    break
                try:
                    ok = await self._repository.renew_owner(self._lease)
                    if not ok:
                        self._snapshot = self._snapshot.model_copy(
                            update={
                                "status": SessionStatus.FAILED,
                                "safety_halted": True,
                                "updated_at": datetime.now(timezone.utc),
                            }
                        )
                        return
                except RepositoryUnavailableError:
                    self._snapshot = self._snapshot.model_copy(
                        update={
                            "status": SessionStatus.DEGRADED,
                            "safety_halted": True,
                            "updated_at": datetime.now(timezone.utc),
                        }
                    )
        except asyncio.CancelledError:
            return

    async def close(self, reason: str = "normal") -> None:
        """Idempotently close session, cancel tasks, persist CLOSED state, release lease."""
        del reason
        async with self._close_lock:
            if self._closed:
                return
            self._closed = True
            await self._dispatcher.stop(drain=True)
            await self._tasks.cancel_all()

            closed_snapshot = self._snapshot.model_copy(
                update={
                    "status": SessionStatus.CLOSED,
                    "revision": self._snapshot.revision + 1,
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            try:
                await self._repository.save_state(closed_snapshot, lease=self._lease)
                self._snapshot = closed_snapshot
            except (StaleEpochError, RepositoryUnavailableError):
                self._snapshot = closed_snapshot

            try:
                await self._repository.release_owner(self._lease)
            except RepositoryUnavailableError:
                pass


class SessionManager:
    """Owns session creation and cross-worker failover recovery (Design Section 5.2 & 5.3)."""

    def __init__(
        self,
        *,
        worker_id: str | None = None,
        repository: SessionRepository,
        config_manager: ConfigManager,
        lease_ttl_seconds: int = 15,
        heartbeat_interval_seconds: float = 5.0,
    ) -> None:
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self._repository = repository
        self._config_manager = config_manager
        self._lease_ttl_seconds = lease_ttl_seconds
        self._heartbeat_interval_seconds = heartbeat_interval_seconds
        self._handles: dict[str, SessionHandle] = {}

    async def create_session(self, request: SessionRequest) -> SessionHandle:
        config = await self._config_manager.load_and_validate(
            request.agent_id,
            version=request.config_version,
        )
        lease = await self._repository.acquire_owner(
            request.session_id,
            self.worker_id,
            self._lease_ttl_seconds,
        )
        try:
            await self._repository.save_config(request.session_id, config)
            snapshot = SessionSnapshot(
                session_id=request.session_id,
                agent_id=request.agent_id,
                user_id=request.user_id,
                room_id=request.room_id,
                status=SessionStatus.ACTIVE,
                worker_id=self.worker_id,
                owner_epoch=lease.owner_epoch,
                generation_id=1,
                revision=1,
                config_version=config.config_version,
                config_hash=config.config_hash(),
                recovery_count=0,
            )
            await self._repository.save_state(snapshot, lease=lease)
            checkpoint = SessionCheckpoint(
                session_id=request.session_id,
                owner_epoch=lease.owner_epoch,
                generation_id=snapshot.generation_id,
                revision=snapshot.revision,
                config_version=config.config_version,
            )
            await self._repository.save_checkpoint(checkpoint, lease=lease)
        except Exception:
            try:
                await self._repository.release_owner(lease)
            except Exception:
                pass
            raise

        handle = SessionHandle(
            snapshot=snapshot,
            config=config,
            lease=lease,
            repository=self._repository,
            heartbeat_interval_seconds=self._heartbeat_interval_seconds,
        )
        self._handles[request.session_id] = handle
        return handle

    async def recover_session(self, request: RecoveryRequest) -> SessionHandle:
        """Recover an existing logical session on a new worker (Design Section 5.3)."""
        prev_state = await self._repository.get_state(request.session_id)
        pinned_config = await self._repository.get_config(request.session_id)
        if prev_state is None or pinned_config is None:
            raise SessionNotFoundError(
                f"Cannot recover session {request.session_id!r}: state or config missing"
            )

        # Acquire ownership atomically (fails with LeaseAcquisitionError if old worker still active)
        new_lease = await self._repository.acquire_owner(
            request.session_id,
            self.worker_id,
            self._lease_ttl_seconds,
        )
        try:
            # Increment generation_id to invalidate any in-flight inferences from the old worker
            recovered_snapshot = prev_state.model_copy(
                update={
                    "room_id": request.room_id or prev_state.room_id,
                    "status": SessionStatus.ACTIVE,
                    "worker_id": self.worker_id,
                    "owner_epoch": new_lease.owner_epoch,
                    "generation_id": prev_state.generation_id + 1,
                    "revision": prev_state.revision + 1,
                    "recovery_count": prev_state.recovery_count + 1,
                    "safety_halted": False,
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            await self._repository.save_state(recovered_snapshot, lease=new_lease)
        except Exception:
            try:
                await self._repository.release_owner(new_lease)
            except Exception:
                pass
            raise

        handle = SessionHandle(
            snapshot=recovered_snapshot,
            config=pinned_config,
            lease=new_lease,
            repository=self._repository,
            heartbeat_interval_seconds=self._heartbeat_interval_seconds,
        )
        self._handles[request.session_id] = handle
        return handle

    async def shutdown(self) -> None:
        handles = list(self._handles.values())
        self._handles.clear()
        for handle in handles:
            await handle.close(reason="sdk_shutdown")
