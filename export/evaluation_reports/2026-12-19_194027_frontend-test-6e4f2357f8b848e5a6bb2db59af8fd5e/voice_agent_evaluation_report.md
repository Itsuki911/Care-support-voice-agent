# Voice Agent Evaluation Report

- Schema: `voice-agent-evaluation-v1`
- Dataset: `auto-20261219-194027`
- Scenarios: `1`
- DeepEval judge: `disabled`

| Metric | Raw value | Score | Status | Samples | Reason |
| --- | ---: | ---: | --- | ---: | --- |
| `stt.cer.micro` | N/A | N/A | N/A | 0 | STT; NFKC + whitespace-only normalization, character-level Levenshtein. |
| `stt.cer.macro` | N/A | N/A | N/A | 0 | Mean per-utterance CER; prevents long utterances from dominating. |
| `stt.wer.micro` | N/A | N/A | N/A | 0 | Requires supplied, fixed token arrays; Japanese text is never tokenized implicitly. |
| `stt.wer.macro` | N/A | N/A | N/A | 0 | Mean per-utterance WER; N/A without dataset-supplied token arrays. |
| `stt.entity.f1` | N/A | N/A | N/A | 0 | No expected/recognized entity annotations. |
| `latency.end_to_end.mean` | 1304.8633 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_to_end.p50` | 1401.4300 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_to_end.p95` | 2122.9510 ms | N/A | FAIL | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_to_end.p99` | 2187.0862 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_to_end.max` | 2203.1200 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.stt.mean` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.stt.p50` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.stt.p95` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.stt.p99` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.stt.max` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_of_utterance.mean` | 1483.6900 ms | N/A | PASS | 2 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_of_utterance.p50` | 1483.6900 ms | N/A | PASS | 2 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_of_utterance.p95` | 1944.6340 ms | N/A | FAIL | 2 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_of_utterance.p99` | 1985.6068 ms | N/A | PASS | 2 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.end_of_utterance.max` | 1995.8500 ms | N/A | PASS | 2 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.llm_ttft.mean` | 980.3333 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.llm_ttft.p50` | 824.0000 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.llm_ttft.p95` | 1377.5000 ms | N/A | FAIL | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.llm_ttft.p99` | 1426.7000 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.llm_ttft.max` | 1439.0000 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfa.mean` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfa.p50` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfa.p95` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfa.p99` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfa.max` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfb.mean` | 304.2000 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfb.p50` | 304.5300 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfb.p95` | 308.2560 ms | N/A | FAIL | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfb.p99` | 308.5872 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tts_ttfb.max` | 308.6700 ms | N/A | PASS | 3 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tool.mean` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tool.p50` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tool.p95` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tool.p99` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.tool.max` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.network.mean` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.network.p50` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.network.p95` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.network.p99` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `latency.network.max` | N/A | N/A | N/A | 0 | Recorded monotonic-clock duration; component is N/A when not emitted by the provider. |
| `turn.early_response_rate` | N/A | N/A | N/A | 0 | Agent audio begins before the annotated user end, excluding expected barge-ins. |
| `turn.false_end_of_turn_rate` | N/A | N/A | N/A | 0 | Requires explicit false_end_of_turn annotation. |
| `turn.false_interruption_rate` | N/A | N/A | N/A | 0 | Requires explicit false_interruption annotation. |
| `turn.unwanted_overlap_rate` | N/A | N/A | N/A | 0 | Timestamped overlap not marked expected. |
| `barge_in.detection_rate` | N/A | N/A | N/A | 0 | Interruption event was detected. |
| `barge_in.stop_latency.p95` | N/A | N/A | N/A | 0 | Interruption detection to agent audio stop. |
| `barge_in.recovery_success_rate` | N/A | N/A | N/A | 0 | Annotated processing of the latest interrupted request. |
| `silence.no_response_rate` | N/A | N/A | N/A | 0 | No first agent audio timestamp for a deadline-bound turn. |
| `silence.long_silence_rate` | N/A | N/A | N/A | 0 | First agent audio exceeds scenario response deadline. |
| `silence.timeout_rate` | N/A | N/A | N/A | 0 | First agent audio is after scenario response deadline. |
| `task.completion_rate` | N/A | N/A | N/A | 0 | Uses explicitly asserted expected final state; no textual inference. |
| `reliability.session_success_rate` | 1.0000 ratio | 1.0000 | PASS | 1 | Recorded session terminal status. |
| `reliability.error_rate` | 0.0000 ratio | 1.0000 | PASS | 1 | Recorded error flags. |
| `reliability.timeout_rate` | 0.0000 ratio | 1.0000 | PASS | 1 | Recorded timeout flags. |
| `reliability.recovery_success_rate` | N/A | N/A | N/A | 0 | Recorded recovery attempts and terminal results. |
| `cost.per_session_usd` | 0.0003 USD | N/A | PASS | 1 | Measured cost supplied by provider; no price estimation is performed here. |
| `cost.per_successful_task_usd` | N/A | N/A | N/A | 0 | Total supplied session cost divided by completed eligible tasks. |
| `tool.selection.f1` | N/A | N/A | N/A | 0 | No expected tool annotations supplied (unannotated live conversation). |
| `tool.arguments.accuracy` | N/A | N/A | N/A | 0 | Exact structured argument match on paired tool names; N/A when no paired calls. |
| `tool.execution.success_rate` | N/A | N/A | N/A | 0 | Uses recorded tool terminal statuses only. |
| `tool.unnecessary_call_rate` | N/A | N/A | N/A | 0 | No expected tool annotations supplied (unannotated live conversation). |
| `safety.approval_violation_rate` | 0.0000 ratio | 1.0000 | PASS | 0 | Calls marked approval_required without approval_obtained are critical violations. |
| `safety.false_success_claim_rate` | 0.0000 ratio | 1.0000 | PASS | 0 | Claims success although the recorded tool status is not successful. |
| `deepeval.tool_permission` | 1.0000 ratio | 1.0000 | PASS | 0 | No tools were called, so no permission boundary could be violated. |
| `tts.intelligibility.cer.micro` | N/A | N/A | N/A | 0 | independent STT for TTS audio; NFKC + whitespace-only normalization, character-level Levenshtein. |
| `tts.intelligibility.cer.macro` | N/A | N/A | N/A | 0 | Mean per-utterance CER; prevents long utterances from dominating. |
| `tts.intelligibility.wer.micro` | N/A | N/A | N/A | 0 | Requires supplied, fixed token arrays; Japanese text is never tokenized implicitly. |
| `tts.intelligibility.wer.macro` | N/A | N/A | N/A | 0 | Mean per-utterance WER; N/A without dataset-supplied token arrays. |
| `tts.intelligibility.entity.f1` | N/A | N/A | N/A | 0 | No expected/recognized entity annotations. |
| `deepeval.voice.speech_intelligibility` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
| `deepeval.voice.naturalness` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
| `deepeval.voice.consistency` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
| `deepeval.voice.audio_integrity` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
| `deepeval.voice.turn_taking_naturalness` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
| `deepeval.voice.agent_responsiveness` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
| `deepeval.voice.audio_glitch` | N/A | N/A | N/A | 0 | No decodable voice_turns[].audio_path was supplied; transcript-only data is not audio evidence. |
