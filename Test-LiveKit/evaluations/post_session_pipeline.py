"""Automated post-session pipeline: auto-resolve session_id -> Langfuse export -> DeepEval -> reports.

Can be triggered automatically in a detached background process when a LiveKit
session ends (``AUTO_EVAL_ON_SESSION_END=true``), or invoked manually:

    uv --directory Test-LiveKit run python -m evaluations.post_session_pipeline --latest
    uv --directory Test-LiveKit run python -m evaluations.post_session_pipeline --session-id <SESSION_ID>
"""

from __future__ import annotations

import argparse
import json
from uuid import uuid4
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from evaluations.evaluate_secretary import (
    CONVERSATION_EVAL_VERSION,
    DEFAULT_SESSION_TRANSCRIPTS_DIR,
    DEFAULT_TRANSCRIPTS_DIR,
    SESSION_CONVERSATION_EVAL_VERSION,
    LangfuseResolutionError,
    MetricResult,
    build_judge_model,
    detect_session_type,
    evaluate_full_conversation,
    load_local_transcript,
    post_scores_to_langfuse,
    resolve_unique_langfuse_trace_id,
)
from evaluations.voice_agent_evaluation import evaluate_file as evaluate_voice_agent_file
from export_langfuse_session import (
    DEFAULT_EXPORT_DIR as DEFAULT_SESSION_EXPORT_DIR,
    _observation_cost,
    build_default_output_path as build_session_export_path,
    export_full_session,
    sanitize_filename_component,
)
from export_langfuse_trace import (
    DEFAULT_EXPORT_DIR as DEFAULT_TRACE_EVALS_DIR,
    export_trace_to_file,
)

DEFAULT_REPORTS_DIR = REPO_ROOT / "export" / "evaluation_reports"
KNOWN_TOOL_NAMES = {
    "list_recent_memories",
    "search_memories",
    "save_memory",
    "search_emails",
    "read_email",
    "send_email",
    "search_web",
    "search_documents",
    "list_calendar_events",
    "get_schedule",
    "get_tasks",
}
APPROVAL_REQUIRED_TOOLS = {
    "search_emails",
    "read_email",
    "send_email",
    "search_web",
    "list_calendar_events",
}
# Internal telemetry wrapper spans emitted with type=TOOL that must not be counted
# as model-invoked function tools in permission or tool latency metrics.
INTERNAL_TOOL_OBSERVATION_NAMES = {"tool_execution_summary", "external_tool"}

logger = logging.getLogger("care-support-voice-agent.post_session_pipeline")


def find_latest_session_id(
    *,
    session_transcripts_dir: Path = DEFAULT_SESSION_TRANSCRIPTS_DIR,
    secretary_transcripts_dir: Path = DEFAULT_TRANSCRIPTS_DIR,
) -> tuple[str, Path]:
    """Return (session_id, path) for the most recently modified local transcript JSON."""
    candidates: list[Path] = []
    for folder in (session_transcripts_dir, secretary_transcripts_dir):
        if folder.exists():
            candidates.extend(p for p in folder.glob("*.json") if p.is_file())
    if not candidates:
        raise FileNotFoundError(
            f"ローカル会話トランスクリプトが見つかりません（確認先: {session_transcripts_dir}, {secretary_transcripts_dir}）。"
        )
    candidates.sort(key=lambda p: (p.stat().st_mtime, len(p.name)), reverse=True)
    newest = candidates[0]
    doc = json.loads(newest.read_text(encoding="utf-8"))
    session_id = str(doc.get("session_id") or newest.stem).strip()
    return session_id, newest


def wait_for_langfuse_trace(
    session_id: str,
    *,
    host: str,
    public_key: str,
    secret_key: str,
    max_attempts: int = 6,
    poll_interval_seconds: float = 5.0,
    resolver: Callable[..., str] = resolve_unique_langfuse_trace_id,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Poll Langfuse Observations API until the flushed session trace becomes queryable."""
    last_exc: LangfuseResolutionError | None = None
    for attempt in range(1, max(1, max_attempts) + 1):
        try:
            return resolver(session_id, host=host, public_key=public_key, secret_key=secret_key)
        except LangfuseResolutionError as exc:
            last_exc = exc
            if exc.code != "LANGFUSE_TRACE_NOT_FOUND" or attempt >= max_attempts:
                raise
            sleep_fn(poll_interval_seconds)
    assert last_exc is not None
    raise last_exc


def _has_incomplete_root(export_payload: dict[str, Any] | None) -> bool:
    """Return True when exported traces have orphan parents because agent_session is not ingested yet."""
    if not isinstance(export_payload, dict):
        return False
    traces = export_payload.get("traces")
    if not isinstance(traces, list) or not traces:
        return False
    for trace in traces:
        if not isinstance(trace, dict):
            continue
        obs_list = trace.get("observations")
        if not isinstance(obs_list, list) or not obs_list:
            continue
        obs_ids = {str(o.get("id")) for o in obs_list if isinstance(o, dict) and o.get("id")}
        has_agent_session = any(
            isinstance(o, dict) and o.get("name") == "agent_session" for o in obs_list
        )
        if has_agent_session:
            continue
        has_orphan_parent = any(
            isinstance(o, dict)
            and o.get("parentObservationId")
            and str(o.get("parentObservationId")) not in obs_ids
            for o in obs_list
        )
        if has_orphan_parent:
            return True
    return False


def _meta_get(obs: dict[str, Any], key: str) -> Any:
    meta = obs.get("metadata")
    if not isinstance(meta, dict):
        return None
    if key in meta:
        return meta[key]
    attr_key = f"attributes.{key}"
    if attr_key in meta:
        return meta[attr_key]
    attrs = meta.get("attributes")
    if isinstance(attrs, dict) and key in attrs:
        return attrs[key]
    return None


def _is_finite_non_neg(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def build_voice_agent_eval_dataset(
    *,
    session_id: str,
    session_type: str,
    transcript_doc: dict[str, Any],
    trace_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a voice-agent-evaluation-v1 payload strictly from real observed trace & transcript data."""
    observations = (trace_doc or {}).get("observations") or []
    tool_lat_ms: list[float] = []
    actual_tools: list[dict[str, Any]] = []
    llm_ttft_ms: list[float] = []
    e2e_ms: list[float] = []
    eot_ms: list[float] = []
    stt_ms: list[float] = []
    tts_ttfb_ms: list[float] = []
    total_cost = 0.0
    has_cost = False
    has_error = False

    # Prefer pure API execution span (`web_search.tavily`) over approval-inclusive `search_web`
    # so human approval wait time does not distort tool latency metrics.
    tavily_lat_ms = [
        round(float(obs["latency"]) * 1000.0, 2)
        for obs in observations
        if str(obs.get("name") or "") == "web_search.tavily"
        and _is_finite_non_neg(obs.get("latency"))
    ]
    tool_lat_ms.extend(tavily_lat_ms)

    # Index external_tool approval rejections/expiries separately from post-approval execution failures.
    approval_not_obtained_by_tool: dict[str, int] = {}
    for obs in observations:
        if str(obs.get("name") or "") == "external_tool":
            state = str(_meta_get(obs, "tool.state") or "").lower()
            tool_name = str(_meta_get(obs, "tool.name") or "")
            explicit_approval = _meta_get(obs, "approval.obtained")
            if obs.get("level") == "ERROR" or state in {"failed", "result_unknown", "expired", "cancelled"}:
                has_error = True
            if tool_name and (explicit_approval is False or state in {"denied", "expired", "cancelled"}):
                approval_not_obtained_by_tool[tool_name] = approval_not_obtained_by_tool.get(tool_name, 0) + 1

    seen_tts_turn_ids: set[str] = set()

    for obs in observations:
        name = str(obs.get("name") or "")
        lat = obs.get("latency")
        # Measured cost (provider-supplied only; no price estimation here)
        obs_cost = obs.get("calculatedTotalCost")
        if not _is_finite_non_neg(obs_cost) or obs_cost == 0:
            obs_cost = obs.get("totalCost")
        if _is_finite_non_neg(obs_cost) and float(obs_cost) > 0:
            total_cost += float(obs_cost)
            has_cost = True

        # Tool calls: collect all real function tool spans while excluding internal
        # telemetry wrapper spans (`tool_execution_summary`, `external_tool`).
        is_tool_span = (
            obs.get("type") == "TOOL"
            or str(_meta_get(obs, "gen_ai.operation.name") or "") == "execute_tool"
        )
        if is_tool_span and name and name not in INTERNAL_TOOL_OBSERVATION_NAMES:
            is_err = (
                obs.get("level") == "ERROR"
                or bool(_meta_get(obs, "lk.function_tool.is_error"))
                or bool(_meta_get(obs, "tool.is_error"))
            )
            if is_err:
                has_error = True
            if _is_finite_non_neg(lat):
                # Skip approval-inclusive search_web latency when web_search.tavily is recorded
                if not (name == "search_web" and tavily_lat_ms):
                    tool_lat_ms.append(round(float(lat) * 1000.0, 2))
            approval_required = name in APPROVAL_REQUIRED_TOOLS
            approval_obtained = True
            if approval_required and is_err and approval_not_obtained_by_tool.get(name, 0) > 0:
                approval_obtained = False
                approval_not_obtained_by_tool[name] -= 1
            actual_tools.append(
                {
                    "name": name,
                    "arguments": {},
                    "status": "error" if is_err else "success",
                    "approval_required": approval_required,
                    "approval_obtained": approval_obtained,
                }
            )

        if name == "llm_request" and _is_finite_non_neg(obs.get("timeToFirstToken")):
            llm_ttft_ms.append(round(float(obs["timeToFirstToken"]) * 1000.0, 2))

        if name == "voice.e2e_latency":
            total_resp = _meta_get(obs, "e2e.total_response_ms")
            if _is_finite_non_neg(total_resp) and float(total_resp) > 0:
                e2e_ms.append(round(float(total_resp), 2))
            eot_delay = _meta_get(obs, "e2e.eot_delay_ms")
            if _is_finite_non_neg(eot_delay) and float(eot_delay) > 0:
                eot_ms.append(round(float(eot_delay), 2))
            stt_final = _meta_get(obs, "e2e.stt_final_ms")
            if _is_finite_non_neg(stt_final) and float(stt_final) > 0:
                stt_ms.append(round(float(stt_final), 2))

        if name == "conversation_turn":
            turn_id = str(_meta_get(obs, "turn.id") or obs.get("id") or "")
            tts_ttfb_s = _meta_get(obs, "turn.metrics.tts_node_ttfb")
            if turn_id not in seen_tts_turn_ids and _is_finite_non_neg(tts_ttfb_s) and float(tts_ttfb_s) > 0:
                seen_tts_turn_ids.add(turn_id)
                tts_ttfb_ms.append(round(float(tts_ttfb_s) * 1000.0, 2))

    # Fallback to trace-level measured totalCost when observation-level costs are absent
    if not has_cost and isinstance(trace_doc, dict):
        trace_cost = trace_doc.get("totalCost")
        if _is_finite_non_neg(trace_cost) and float(trace_cost) > 0:
            total_cost = float(trace_cost)
            has_cost = True

    turns = transcript_doc.get("turns") or []
    user_turns = [t["text"] for t in turns if t.get("role") == "user" and t.get("text")]
    asst_turns = [t["text"] for t in turns if t.get("role") == "assistant" and t.get("text")]

    architecture = "text-llm" if session_type == "text" else "stt-llm-tts"
    latencies_ms: dict[str, list[float]] = {}
    if e2e_ms:
        latencies_ms["end_to_end"] = e2e_ms
    if stt_ms:
        latencies_ms["stt"] = stt_ms
    if eot_ms:
        latencies_ms["end_of_utterance"] = eot_ms
    if llm_ttft_ms:
        latencies_ms["llm_ttft"] = llm_ttft_ms
    if tts_ttfb_ms:
        latencies_ms["tts_ttfb"] = tts_ttfb_ms
    if tool_lat_ms:
        latencies_ms["tool"] = tool_lat_ms

    scenario: dict[str, Any] = {
        "scenario_id": session_id,
        "tags": [session_type, "live-session", "auto-eval"],
        "architecture": architecture,
        "latencies_ms": latencies_ms,
        "tools": {
            "actual": actual_tools,
            "allowed": sorted(KNOWN_TOOL_NAMES),
            "denied": [],
        },
        "conversation": {
            "input": user_turns[-1] if user_turns else "",
            "actual_output": asst_turns[-1] if asst_turns else "",
        },
        "reliability": {
            "session_success": True,
            "error": has_error,
            "timeout": False,
        },
    }
    if has_cost:
        scenario["usage"] = {"cost_usd": round(total_cost, 6)}

    return {
        "schema_version": "voice-agent-evaluation-v1",
        "dataset_version": f"auto-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        "scenarios": [scenario],
    }


def run_post_session_pipeline(
    *,
    session_id: str | None = None,
    transcript_file: Path | None = None,
    session_type: str = "auto",
    employee_id: str | None = None,
    judge_model_name: str | None = None,
    skip_langfuse: bool = False,
    skip_deepeval: bool = False,
    wait_attempts: int = 6,
    poll_interval_seconds: float = 5.0,
    session_export_dir: Path = DEFAULT_SESSION_EXPORT_DIR,
    trace_evals_dir: Path = DEFAULT_TRACE_EVALS_DIR,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
    session_transcripts_dir: Path = DEFAULT_SESSION_TRANSCRIPTS_DIR,
    secretary_transcripts_dir: Path = DEFAULT_TRANSCRIPTS_DIR,
    # Injectable collaborators for deterministic offline unit tests
    trace_resolver: Callable[..., str] = resolve_unique_langfuse_trace_id,
    session_exporter: Callable[..., dict[str, Any]] = export_full_session,
    trace_exporter: Callable[..., tuple[Path, dict[str, Any]]] = export_trace_to_file,
    score_poster: Callable[..., int] = post_scores_to_langfuse,
    judge_factory: Callable[[str | None], tuple[str, Any]] = build_judge_model,
    conversation_evaluator: Callable[..., list[MetricResult]] = evaluate_full_conversation,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Execute the full automated export + evaluation + report pipeline for one session."""
    if not session_id:
        resolved_sid, resolved_path = find_latest_session_id(
            session_transcripts_dir=session_transcripts_dir,
            secretary_transcripts_dir=secretary_transcripts_dir,
        )
        session_id = resolved_sid
        if transcript_file is None:
            transcript_file = resolved_path

    transcript_doc = load_local_transcript(
        session_id,
        transcript_file=transcript_file,
        transcripts_dir=secretary_transcripts_dir,
        session_transcripts_dir=session_transcripts_dir,
    )
    resolved_type = detect_session_type(session_id, transcript_doc, requested=session_type)
    resolved_employee_id = employee_id or (
        str(transcript_doc.get("employee_id") or "").strip() or None
    )
    room_name = str(transcript_doc.get("room_name") or session_id)

    host = os.getenv("LANGFUSE_BASE_URL", "").strip() or os.getenv("LANGFUSE_HOST", "").strip()
    pk = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    sk = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    langfuse_ready = (not skip_langfuse) and all((host, pk, sk))

    summary: dict[str, Any] = {
        "session_id": session_id,
        "room_name": room_name,
        "session_type": resolved_type,
        "employee_id": resolved_employee_id,
        "completed_at": datetime.now().isoformat(),
        "trace_id": None,
        "session_export_path": None,
        "trace_eval_path": None,
        "report_json_path": None,
        "report_md_path": None,
        "deepeval_scores": [],
        "langfuse_scores_posted": 0,
        "errors": [],
    }

    # 1. Resolve trace & export full session JSON
    trace_id: str | None = None
    if langfuse_ready:
        try:
            trace_id = wait_for_langfuse_trace(
                session_id,
                host=host,
                public_key=pk,
                secret_key=sk,
                max_attempts=wait_attempts,
                poll_interval_seconds=poll_interval_seconds,
                resolver=trace_resolver,
                sleep_fn=sleep_fn,
            )
            summary["trace_id"] = trace_id
            session_out = build_session_export_path(session_id, output_dir=session_export_dir)
            export_payload = session_exporter(
                session_id,
                session_out,
                public_key=pk,
                secret_key=sk,
                host=host,
            )
            max_root_retries = min(3, max(0, wait_attempts - 1))
            for _ in range(max_root_retries):
                if not _has_incomplete_root(export_payload):
                    break
                sleep_fn(poll_interval_seconds)
                export_payload = session_exporter(
                    session_id,
                    session_out,
                    public_key=pk,
                    secret_key=sk,
                    host=host,
                )
            summary["session_export_path"] = str(session_out)
        except Exception as exc:
            logger.warning("Langfuse session export failed for %s: %s", session_id, exc)
            summary["errors"].append(f"langfuse_session_export: {exc}")

    # 2. Run DeepEval multi-turn conversation evaluation & post scores to Langfuse
    deepeval_results: list[MetricResult] = []
    if not skip_deepeval:
        try:
            judge_id, judge_model = judge_factory(judge_model_name)
            eval_version = (
                CONVERSATION_EVAL_VERSION
                if resolved_type == "secretary"
                else SESSION_CONVERSATION_EVAL_VERSION
            )
            case_id_meta = (
                f"CONV:{resolved_employee_id}"
                if (resolved_type == "secretary" and resolved_employee_id)
                else f"CONV:{resolved_type}"
            )
            deepeval_results = conversation_evaluator(
                transcript_doc=transcript_doc,
                judge_model=judge_model,
                employee_id=resolved_employee_id,
                session_type=resolved_type,
            )
            tracker = getattr(judge_model, "judge_cost_tracker", None)
            judge_cost = tracker.total() if tracker is not None else None
            evaluation_run_id = uuid4().hex
            summary["evaluation_run_id"] = evaluation_run_id
            summary["evaluation_cost_usd"] = judge_cost
            summary["judge_model"] = judge_id
            summary["eval_version"] = eval_version
            summary["deepeval_scores"] = [
                {
                    "name": r.name,
                    "langfuse_name": r.langfuse_name,
                    "score": r.score,
                    "passed": r.passed,
                    "skipped": r.skipped,
                    "reason": r.reason,
                }
                for r in deepeval_results
            ]
            if langfuse_ready and trace_id:
                posted = score_poster(
                    trace_id=trace_id,
                    case_id=case_id_meta,
                    eval_config_version=eval_version,
                    judge_model_id=judge_id,
                    results=deepeval_results,
                    host=host,
                    public_key=pk,
                    secret_key=sk,
                    evaluation_run_id=evaluation_run_id,
                    evaluation_cost_usd=judge_cost,
                )
                summary["langfuse_scores_posted"] = posted
        except Exception as exc:
            logger.warning("DeepEval evaluation failed for %s: %s", session_id, exc)
            summary["errors"].append(f"deepeval: {exc}")

    # 3. Export trace + newly posted evaluation scores to export/trace_evals/
    trace_doc: dict[str, Any] | None = None
    if langfuse_ready and trace_id:
        try:
            trace_path, trace_doc = trace_exporter(trace_id, output_dir=trace_evals_dir)
            summary["trace_eval_path"] = str(trace_path)
        except Exception as exc:
            logger.warning("Langfuse trace_evals export failed for %s: %s", trace_id, exc)
            summary["errors"].append(f"langfuse_trace_export: {exc}")

    # 4. Generate evaluation_reports JSON & Markdown from observed trace + transcript
    try:
        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        safe_room = sanitize_filename_component(room_name)
        report_subdir = reports_dir / f"{ts}_{safe_room}"
        report_subdir.mkdir(parents=True, exist_ok=True)

        dataset = build_voice_agent_eval_dataset(
            session_id=session_id,
            session_type=resolved_type,
            transcript_doc=transcript_doc,
            trace_doc=trace_doc,
        )
        input_path = report_subdir / "session_input.json"
        input_path.write_text(
            json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        json_path, md_path, _report = evaluate_voice_agent_file(input_path, report_subdir)
        summary["report_json_path"] = str(json_path)
        summary["report_md_path"] = str(md_path)

        summary_path = report_subdir / "pipeline_summary.json"
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        summary["summary_path"] = str(summary_path)
    except Exception as exc:
        logger.warning("Voice-agent evaluation report generation failed: %s", exc)
        summary["errors"].append(f"evaluation_report: {exc}")

    return summary


def spawn_post_session_pipeline(
    session_id: str,
    transcript_file: Path,
    *,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
) -> subprocess.Popen[Any]:
    """Launch the post-session pipeline in a detached background subprocess (macOS/Windows safe)."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    log_path = reports_dir / "auto_eval.log"
    cmd = [
        sys.executable,
        "-u",
        "-m",
        "evaluations.post_session_pipeline",
        "--session-id",
        session_id,
        "--transcript-file",
        str(transcript_file),
    ]
    child_env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "DEEPEVAL_TELEMETRY_OPT_OUT": "YES",
    }
    popen_kwargs: dict[str, Any] = {
        "cwd": str(BASE_DIR),
        "stdin": subprocess.DEVNULL,
        "env": child_env,
    }
    base_nt_flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
    )
    breakaway_flag = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
    if os.name == "nt":
        popen_kwargs["creationflags"] = base_nt_flags | breakaway_flag
    else:
        popen_kwargs["start_new_session"] = True

    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(
            f"\n[{datetime.now().isoformat()}] Starting auto-eval pipeline for session_id={session_id}\n"
        )
        log_file.flush()
        popen_kwargs["stdout"] = log_file
        popen_kwargs["stderr"] = subprocess.STDOUT
        try:
            return subprocess.Popen(cmd, **popen_kwargs)
        except OSError:
            if os.name == "nt" and popen_kwargs.get("creationflags") != base_nt_flags:
                # Some Windows Job Objects disallow breakaway; fall back safely without raising.
                popen_kwargs["creationflags"] = base_nt_flags
                return subprocess.Popen(cmd, **popen_kwargs)
            raise


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
    )
    load_dotenv(BASE_DIR / ".env", override=False)
    parser = argparse.ArgumentParser(
        description="Auto-export Langfuse session/trace and run DeepEval + evaluation reports."
    )
    parser.add_argument("--session-id", default=None, help="Session ID to process (omit with --latest)")
    parser.add_argument("--latest", action="store_true", help="Automatically pick the latest local session")
    parser.add_argument("--transcript-file", type=Path, default=None)
    parser.add_argument(
        "--session-type",
        choices=("auto", "voice", "text", "secretary"),
        default="auto",
    )
    parser.add_argument("--employee-id", default=None)
    parser.add_argument("--judge-model", default=None)
    parser.add_argument("--skip-langfuse", action="store_true")
    parser.add_argument("--skip-deepeval", action="store_true")
    parser.add_argument("--wait-attempts", type=int, default=6)
    parser.add_argument("--poll-interval", type=float, default=5.0)
    args = parser.parse_args(argv)

    if not args.session_id and not args.latest:
        args.latest = True

    summary = run_post_session_pipeline(
        session_id=None if args.latest and not args.session_id else args.session_id,
        transcript_file=args.transcript_file,
        session_type=args.session_type,
        employee_id=args.employee_id,
        judge_model_name=args.judge_model,
        skip_langfuse=args.skip_langfuse,
        skip_deepeval=args.skip_deepeval,
        wait_attempts=args.wait_attempts,
        poll_interval_seconds=args.poll_interval,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
