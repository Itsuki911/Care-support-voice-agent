"""Pure-Python baseline benchmark for Phase 5 Rust comparison (RUST_COMPONENTS_TECHNICAL_REFERENCE.md Section 8)."""

from __future__ import annotations

import json
import math
import time

from conversation_controller import (
    AgentState,
    AudioFormat,
    AudioPreprocessor,
    ControllerConfig,
    DecisionContext,
    ExecutionGuard,
    FeatureMode,
    GuardLimits,
    RuleBasedController,
    UserState,
)


def _percentiles_us(samples_ns: list[int]) -> dict[str, float]:
    ordered = sorted(samples_ns)
    n = len(ordered)

    def pct(p: float) -> float:
        idx = min(n - 1, max(0, math.ceil(n * p) - 1))
        return round(ordered[idx] / 1000.0, 3)

    total_ms = sum(ordered) / 1_000_000.0
    return {
        "iterations": n,
        "total_ms": round(total_ms, 3),
        "p50_us": pct(0.50),
        "p95_us": pct(0.95),
        "p99_us": pct(0.99),
        "ops_per_sec": round(n / (total_ms / 1000.0), 1) if total_ms > 0 else 0.0,
    }


def bench_controller(iterations: int = 10_000) -> dict[str, float]:
    ctrl = RuleBasedController(
        ControllerConfig(
            features={
                "backchannel": FeatureMode.ACTIVE,
                "silence_prompt": FeatureMode.ACTIVE,
            }
        )
    )
    ctx = DecisionContext(
        session_id="bench-1",
        turn_id="t1",
        generation_id=1,
        owner_epoch=1,
        expected_epoch=1,
        expected_generation_id=1,
        config_version="v1",
        user_state=UserState.SPEAKING,
        agent_state=AgentState.IDLE,
        user_speech_ms=2400,
        silence_ms=0,
        since_last_backchannel_ms=5000,
    )
    timings: list[int] = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        ctrl.decide(ctx)
        timings.append(time.perf_counter_ns() - t0)
    return _percentiles_us(timings)


def bench_guard(iterations: int = 10_000) -> dict[str, float]:
    guard = ExecutionGuard(
        GuardLimits(max_session_steps=iterations + 100, max_turn_steps=iterations + 100, max_task_steps=iterations + 100)
    )
    timings: list[int] = []
    for i in range(iterations):
        t0 = time.perf_counter_ns()
        guard.check_tool_call(tool_name="get_schedule", arguments={"day": f"d-{i % 50}"})
        timings.append(time.perf_counter_ns() - t0)
    return _percentiles_us(timings)


def bench_audio(frames: int = 1_000) -> dict[str, float]:
    proc = AudioPreprocessor(audio_format=AudioFormat(sample_rate=16000, frame_duration_ms=20))
    frame = [int(16384 * math.sin(2.0 * math.pi * 440.0 * i / 16000.0)) for i in range(320)]
    timings: list[int] = []
    for i in range(frames):
        t0 = time.perf_counter_ns()
        proc.process_samples(frame, presentation_ts_ms=i * 20)
        timings.append(time.perf_counter_ns() - t0)
    return _percentiles_us(timings)


def main() -> None:
    report = {
        "controller_10k": bench_controller(10_000),
        "guard_10k": bench_guard(10_000),
        "audio_16khz_20ms_1k": bench_audio(1_000),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
