"""Top-level ConversationControllerSDK facade (Design Section 3.2)."""

from __future__ import annotations

from conversation_controller.core.config_manager import ConfigManager
from conversation_controller.core.session_manager import SessionHandle, SessionManager
from conversation_controller.interfaces.config_provider import ConfigProvider
from conversation_controller.interfaces.repository import SessionRepository
from conversation_controller.models.session import RecoveryRequest, SessionRequest


class ConversationControllerSDK:
    """Framework-agnostic entry point for creating and recovering voice sessions."""

    def __init__(
        self,
        *,
        repository: SessionRepository,
        config_provider: ConfigProvider,
        worker_id: str | None = None,
        lease_ttl_seconds: int = 15,
        heartbeat_interval_seconds: float = 5.0,
    ) -> None:
        self._repository = repository
        self._config_manager = ConfigManager(config_provider)
        self._session_manager = SessionManager(
            worker_id=worker_id,
            repository=repository,
            config_manager=self._config_manager,
            lease_ttl_seconds=lease_ttl_seconds,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
        )
        self._initialized = False

    @property
    def worker_id(self) -> str:
        return self._session_manager.worker_id

    async def initialize(self) -> None:
        self._initialized = True

    async def create_session(self, request: SessionRequest) -> SessionHandle:
        if not self._initialized:
            await self.initialize()
        return await self._session_manager.create_session(request)

    async def recover_session(self, request: RecoveryRequest) -> SessionHandle:
        if not self._initialized:
            await self.initialize()
        return await self._session_manager.recover_session(request)

    async def shutdown(self) -> None:
        await self._session_manager.shutdown()
        await self._repository.close()
        self._initialized = False
