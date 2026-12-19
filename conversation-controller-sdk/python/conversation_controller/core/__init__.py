"""Core management exports."""

from conversation_controller.core.config_manager import ConfigManager, StaticConfigProvider
from conversation_controller.core.event_dispatcher import (
    DispatcherMetrics,
    SessionEventDispatcher,
)
from conversation_controller.core.session_manager import SessionHandle, SessionManager
from conversation_controller.core.task_manager import SessionTaskManager

__all__ = [
    "ConfigManager",
    "DispatcherMetrics",
    "SessionEventDispatcher",
    "SessionHandle",
    "SessionManager",
    "SessionTaskManager",
    "StaticConfigProvider",
]
