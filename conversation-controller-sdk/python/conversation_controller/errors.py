"""Typed error hierarchy for Conversation Controller SDK."""

from __future__ import annotations


class ControllerSDKError(Exception):
    """Base error for all Conversation Controller SDK failures."""

    code: str = "SDK_ERROR"
    retryable: bool = False

    def __init__(self, message: str, *, code: str | None = None, retryable: bool | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable


class ConfigValidationError(ControllerSDKError):
    code = "CONFIG_VALIDATION_ERROR"
    retryable = False


class LeaseAcquisitionError(ControllerSDKError):
    code = "LEASE_ACQUISITION_ERROR"
    retryable = True


class StaleEpochError(ControllerSDKError):
    code = "STALE_EPOCH"
    retryable = False


class SessionNotFoundError(ControllerSDKError):
    code = "SESSION_NOT_FOUND"
    retryable = False


class SessionClosedError(ControllerSDKError):
    code = "SESSION_CLOSED"
    retryable = False


class RepositoryUnavailableError(ControllerSDKError):
    code = "REPOSITORY_UNAVAILABLE"
    retryable = True


class QueueOverloadError(ControllerSDKError):
    code = "QUEUE_OVERLOAD"
    retryable = True
