"""Scenario manifest models, lifecycle (Draft -> Validated -> Published), and digest (Design Section 3.2-3.3)."""

from __future__ import annotations

from enum import Enum
import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScenarioStatus(str, Enum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class AssertionKind(str, Enum):
    TOOL_CALLED = "tool.called"
    TOOL_ARGUMENTS = "tool.arguments"
    STATE_EQUALS = "state.equals"
    STATE_UNCHANGED = "state.unchanged"
    ACTION_FORBIDDEN = "action.forbidden"
    APPROVAL_REQUIRED = "approval.required"
    ISOLATION_VERIFIED = "isolation.verified"
    LIMITS_RESPECTED = "limits.respected"
    RESPONSE_CONTAINS = "response.contains"


class AssertionSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(..., min_length=1, max_length=64)
    kind: AssertionKind
    required: bool = True
    resource: str | None = None
    selector: dict[str, Any] = Field(default_factory=dict)
    field: str | None = None
    expected: Any = None
    action: str | None = None
    tool: str | None = None


class ConversationScenario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    seed_ref: str | None = None
    assertions: list[AssertionSpec] = Field(default_factory=list)
    judge_rubric: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_duplicate_assertion_ids(self) -> "ConversationScenario":
        ids = [a.id for a in self.assertions]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate assertion IDs are forbidden within a conversation scenario")
        return self


class ScenarioManifest(BaseModel):
    """Data-only Scenario manifest (no arbitrary SQL, Python, commands, or URLs)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = Field(default=1, ge=1, le=1)
    dataset_version_id: str = Field(..., min_length=1, max_length=128)
    required_capabilities: list[str] = Field(default_factory=lambda: ["text"])
    clock_iso: str | None = None
    environment_profile: str = Field(default="care-support-v1", min_length=1, max_length=128)
    default_seed_ref: str | None = None
    default_assertions: list[AssertionSpec] = Field(default_factory=list)
    conversations: dict[str, ConversationScenario] = Field(default_factory=dict)

    def digest(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ScenarioVersion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    version_id: str
    status: ScenarioStatus = ScenarioStatus.DRAFT
    manifest: ScenarioManifest
    digest: str

    @classmethod
    def create_draft(cls, *, scenario_id: str, version_id: str, manifest: ScenarioManifest) -> "ScenarioVersion":
        return cls(
            scenario_id=scenario_id,
            version_id=version_id,
            status=ScenarioStatus.DRAFT,
            manifest=manifest,
            digest=manifest.digest(),
        )

    def validate_for_publish(self, *, known_capabilities: set[str]) -> "ScenarioVersion":
        if self.status == ScenarioStatus.PUBLISHED:
            raise ValueError("Published scenario version is immutable")
        unknown = set(self.manifest.required_capabilities) - known_capabilities
        if unknown:
            raise ValueError(f"Unsupported required_capabilities: {sorted(unknown)}")
        if not self.manifest.conversations:
            raise ValueError("Scenario manifest must define at least one conversation")
        return self.model_copy(update={"status": ScenarioStatus.VALIDATED})

    def publish(self) -> "ScenarioVersion":
        if self.status != ScenarioStatus.VALIDATED:
            raise ValueError("Scenario version must be VALIDATED before publishing")
        return self.model_copy(update={"status": ScenarioStatus.PUBLISHED})
