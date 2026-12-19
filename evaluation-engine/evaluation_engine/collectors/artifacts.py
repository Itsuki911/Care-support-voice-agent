"""Immutable Artifact Store with secret masking and atomic rename (Design Section 13.2 & T17)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_SECRET_KEY_PATTERNS = re.compile(
    r"(api[_-]?key|secret|token|password|authorization|dsn|connection[_-]?string|credential)",
    re.IGNORECASE,
)
_SECRET_VALUE_PATTERNS = re.compile(
    r"(sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{8,}|postgresql(\+psycopg)?://[^@\s]+@)",
    re.IGNORECASE,
)


def redact_secrets(value: Any) -> Any:
    """Recursively redact credential-like keys and values before persisting artifacts (T17)."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            if _SECRET_KEY_PATTERNS.search(str(k)):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_secrets(v)
        return cleaned
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, str):
        return _SECRET_VALUE_PATTERNS.sub("[REDACTED]", value)
    return value


class SessionArtifactBundle(BaseModel):
    """Structured evidence collected for one evaluated conversation session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    session_id: str
    conversation_id: str
    final_response: str = ""
    events: list[dict[str, Any]] = Field(default_factory=list)
    db_before: dict[str, Any] = Field(default_factory=dict)
    db_after: dict[str, Any] = Field(default_factory=dict)
    db_audit_actions: list[dict[str, Any]] = Field(default_factory=list)
    approvals: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    isolation_verified: bool | None = None
    missing_evidence: list[str] = Field(default_factory=list)


class ArtifactManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = 1
    run_id: str
    session_id: str
    files: dict[str, str]  # filename -> sha256
    missing_evidence: list[str] = Field(default_factory=list)
    bundle_digest: str


def _atomic_write_text(path: Path, content: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    data = content.encode("utf-8")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return hashlib.sha256(data).hexdigest()


class ArtifactStore:
    """Writes immutable, redacted session artifacts atomically with manifest verification."""

    def __init__(self, root_dir: Path) -> None:
        self._root = Path(root_dir)

    def save_bundle(self, bundle: SessionArtifactBundle) -> ArtifactManifest:
        session_dir = self._root / bundle.run_id / bundle.session_id
        manifest_path = session_dir / "manifest.json"
        if manifest_path.exists():
            raise FileExistsError(
                f"Artifact manifest already exists and is immutable: {manifest_path}"
            )

        redacted = SessionArtifactBundle.model_validate(redact_secrets(bundle.model_dump(mode="json")))
        file_digests: dict[str, str] = {}

        def write_json(name: str, obj: Any) -> None:
            text = json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2)
            file_digests[name] = _atomic_write_text(session_dir / name, text)

        def write_jsonl(name: str, rows: list[dict[str, Any]]) -> None:
            text = "\n".join(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)
            file_digests[name] = _atomic_write_text(session_dir / name, text)

        write_jsonl("events.jsonl", redacted.events)
        write_json("db_before.json", redacted.db_before)
        write_json("db_after.json", redacted.db_after)
        write_json("db_audit.json", redacted.db_audit_actions)
        write_jsonl("approvals.jsonl", redacted.approvals)
        write_json("usage.json", redacted.usage)
        write_json(
            "isolation.json",
            {
                "isolation_verified": redacted.isolation_verified,
                "final_response": redacted.final_response,
            },
        )

        bundle_digest = hashlib.sha256(
            json.dumps(file_digests, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        manifest = ArtifactManifest(
            run_id=redacted.run_id,
            session_id=redacted.session_id,
            files=file_digests,
            missing_evidence=list(redacted.missing_evidence),
            bundle_digest=bundle_digest,
        )
        _atomic_write_text(manifest_path, manifest.model_dump_json(indent=2))
        return manifest

    def verify_manifest(self, *, run_id: str, session_id: str) -> bool:
        session_dir = self._root / run_id / session_id
        manifest_path = session_dir / "manifest.json"
        if not manifest_path.exists():
            return False
        manifest = ArtifactManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        for fname, expected_sha in manifest.files.items():
            fpath = session_dir / fname
            if not fpath.exists():
                return False
            actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
            if actual_sha != expected_sha:
                return False
        return True
