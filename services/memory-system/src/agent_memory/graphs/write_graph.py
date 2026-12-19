"""LangGraph memory write & approval interrupt/resume workflow (Design Section 9)."""

from __future__ import annotations

from typing import Any, TypedDict
import uuid

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agent_memory.adapters.mem0_adapter import LongTermStoreAdapter

SENSITIVE_KEYWORDS = ("パスワード", "暗証番号", "口座番号", "password", "secret", "token")
VALID_MEMORY_TYPES = frozenset({"episodic", "semantic", "procedural"})


class MemoryWriteState(TypedDict, total=False):
    task_id: str
    operation_id: str
    user_id: str
    candidate_text: str
    memory_type: str
    confidence: float
    importance: float
    requires_approval: bool
    proposed_action: str  # ADD | NOOP | REVIEW
    reason_code: str
    approval_decision: str | None  # APPROVED | REJECTED
    app_memory_id: str | None
    mem0_id: str | None
    final_status: str  # SUCCEEDED | NOOP | REJECTED


def build_memory_write_graph(
    *,
    store: LongTermStoreAdapter,
    checkpointer: Any | None = None,
):
    """Compile LangGraph StateGraph for classify -> rule_judge -> approval_gate -> apply."""

    async def classify_and_filter(state: MemoryWriteState) -> MemoryWriteState:
        text = (state.get("candidate_text") or "").strip()
        mtype = (state.get("memory_type") or "semantic").lower()
        if mtype not in VALID_MEMORY_TYPES:
            mtype = "semantic"
        confidence = float(state.get("confidence", 0.85))
        importance = float(state.get("importance", 0.6))

        if not text:
            return {
                "memory_type": mtype,
                "proposed_action": "NOOP",
                "reason_code": "empty_candidate",
                "requires_approval": False,
            }

        # Policy filter: forbid storing raw secrets/credentials
        lower = text.lower()
        if any(kw in lower for kw in SENSITIVE_KEYWORDS):
            return {
                "memory_type": mtype,
                "proposed_action": "NOOP",
                "reason_code": "forbidden_secret_attribute",
                "requires_approval": False,
            }

        if confidence < 0.6:
            return {
                "memory_type": mtype,
                "proposed_action": "NOOP",
                "reason_code": "low_confidence",
                "requires_approval": False,
            }

        # Design Section 5 & 9: Procedural memories require explicit approval gate
        needs_approval = bool(state.get("requires_approval", False)) or (mtype == "procedural")
        return {
            "memory_type": mtype,
            "confidence": confidence,
            "importance": importance,
            "proposed_action": "ADD",
            "reason_code": "rule_accepted",
            "requires_approval": needs_approval,
        }

    def route_after_filter(state: MemoryWriteState) -> str:
        if state.get("proposed_action") != "ADD":
            return "finalize_noop"
        if state.get("requires_approval"):
            return "approval_gate"
        return "apply_to_store"

    async def approval_gate(state: MemoryWriteState) -> MemoryWriteState:
        # Pause graph execution and persist checkpoint to PostgreSQL until human/approver resumes
        resume_payload = interrupt(
            {
                "kind": "memory_approval_required",
                "operation_id": state["operation_id"],
                "user_id": state["user_id"],
                "memory_type": state["memory_type"],
                "reason": "procedural_or_sensitive_memory",
            }
        )
        approved = bool(
            isinstance(resume_payload, dict) and resume_payload.get("approved") is True
        )
        if not approved:
            return {
                "approval_decision": "REJECTED",
                "proposed_action": "NOOP",
                "reason_code": "approval_rejected",
                "final_status": "NOOP",
            }
        return {
            "approval_decision": "APPROVED",
            "proposed_action": "ADD",
            "reason_code": "approval_granted",
        }

    def route_after_approval(state: MemoryWriteState) -> str:
        if state.get("approval_decision") == "APPROVED":
            return "apply_to_store"
        return "finalize_noop"

    async def apply_to_store(state: MemoryWriteState) -> MemoryWriteState:
        app_mem_id = uuid.uuid4()
        op_id = uuid.UUID(state["operation_id"])
        mem0_id = await store.add_memory(
            user_id=state["user_id"],
            text=state["candidate_text"],
            memory_type=state["memory_type"],
            operation_id=op_id,
            app_memory_id=app_mem_id,
            metadata={"task_id": state["task_id"]},
        )
        return {
            "app_memory_id": str(app_mem_id),
            "mem0_id": str(mem0_id),
            "final_status": "SUCCEEDED",
        }

    async def finalize_noop(state: MemoryWriteState) -> MemoryWriteState:
        return {"final_status": "NOOP"}

    builder = StateGraph(MemoryWriteState)
    builder.add_node("classify_and_filter", classify_and_filter)
    builder.add_node("approval_gate", approval_gate)
    builder.add_node("apply_to_store", apply_to_store)
    builder.add_node("finalize_noop", finalize_noop)

    builder.add_edge(START, "classify_and_filter")
    builder.add_conditional_edges(
        "classify_and_filter",
        route_after_filter,
        {
            "approval_gate": "approval_gate",
            "apply_to_store": "apply_to_store",
            "finalize_noop": "finalize_noop",
        },
    )
    builder.add_conditional_edges(
        "approval_gate",
        route_after_approval,
        {
            "apply_to_store": "apply_to_store",
            "finalize_noop": "finalize_noop",
        },
    )
    builder.add_edge("apply_to_store", END)
    builder.add_edge("finalize_noop", END)

    return builder.compile(checkpointer=checkpointer)
