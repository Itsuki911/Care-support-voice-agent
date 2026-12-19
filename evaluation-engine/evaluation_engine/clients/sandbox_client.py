"""Typed Python client for Go SandboxEngine control plane (protocols/proto/sandbox/v1/sandbox.proto)."""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field


class SandboxClientError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"SandboxEngine HTTP {status_code}: {message}")
        self.status_code = status_code


class ConversationSpecPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: str
    input_ref: str
    scenario_ref: str


class RunStatusPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    state: str
    completed: int = Field(ge=0)
    total: int = Field(ge=0)


class SandboxEngineClient:
    """Zero-dependency HTTP/JSON-RPC client matching `sandbox.v1.SandboxEngine`."""

    def __init__(
        self,
        base_url: str,
        *,
        service_token: str,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = service_token
        self._timeout = timeout_seconds

    def _post(self, method_path: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(
            url=f"{self._base_url}{method_path}",
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
        )
        try:
            with urlopen(req, timeout=self._timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise SandboxClientError(exc.code, body) from exc

    def start_run(
        self,
        *,
        run_id: str,
        config_digest: str,
        agent_version_id: str,
        parallelism: int,
        conversations: list[ConversationSpecPayload],
    ) -> str:
        res = self._post(
            "/sandbox.v1.SandboxEngine/StartRun",
            {
                "run_id": run_id,
                "config_digest": config_digest,
                "agent_version_id": agent_version_id,
                "parallelism": parallelism,
                "conversations": [c.model_dump(mode="json") for c in conversations],
            },
        )
        return str(res["run_id"])

    def get_run(self, run_id: str) -> RunStatusPayload:
        res = self._post("/sandbox.v1.SandboxEngine/GetRun", {"run_id": run_id})
        return RunStatusPayload.model_validate(res)

    def stop_run(self, run_id: str, *, reason: str = "user") -> RunStatusPayload:
        res = self._post(
            "/sandbox.v1.SandboxEngine/StopRun",
            {"run_id": run_id, "reason": reason},
        )
        return RunStatusPayload.model_validate(res)

    def ack_artifact(self, *, run_id: str, session_id: str, digest: str) -> bool:
        res = self._post(
            "/sandbox.v1.SandboxEngine/AckArtifact",
            {"run_id": run_id, "session_id": session_id, "digest": digest},
        )
        return bool(res.get("accepted"))
