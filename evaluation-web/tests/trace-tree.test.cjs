const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const vm = require('node:vm');

function loadTraceTree() {
  const source = fs.readFileSync(path.join(__dirname, '../app/trace-tree.ts'), 'utf8');
  const js = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const exports = {};
  vm.runInNewContext(js, { exports, require, Map, Set, Number, String, Boolean, Array, Object });
  return exports;
}

test('親子ツリー構築と親欠損スパン検出が正しく動作する', () => {
  const { buildObservationTree } = loadTraceTree();
  const items = [
    { id: 'root', traceId: 't1', startTime: '2026-12-03T00:00:00Z', name: 'agent_session', parentObservationId: null },
    { id: 'child1', traceId: 't1', startTime: '2026-12-03T00:00:01Z', name: 'llm_request', parentObservationId: 'root', metadata: { 'turn.correlation_id': 'turn-1-aaa' } },
    { id: 'grandchild', traceId: 't1', startTime: '2026-12-03T00:00:02Z', name: 'tool_execution_summary', parentObservationId: 'child1' },
    { id: 'orphan1', traceId: 't1', startTime: '2026-12-03T00:00:03Z', name: 'memory.prompt_injection', parentObservationId: 'missing-parent' },
  ];
  const tree = buildObservationTree(items);
  assert.equal(tree.rootCount, 1);
  assert.equal(tree.orphanCount, 1);
  assert.equal(tree.maxDepth, 2);
  assert.equal(
    JSON.stringify(tree.nodes.map(n => [n.obs.id, n.depth, n.orphan])),
    JSON.stringify([
      ['root', 0, false],
      ['child1', 1, false],
      ['grandchild', 2, false],
      ['orphan1', 0, true],
    ]),
  );
  assert.equal(tree.nodes[1].turnCorrelationId, 'turn-1-aaa');
});

test('音声制御・E2E・Memory統合テレメトリを安全に抽出する', () => {
  const { extractVoiceTelemetry } = loadTraceTree();
  const items = [
    {
      id: 'o1', traceId: 't1', startTime: '2026-12-03T00:00:01Z', name: 'voice.turn_detection',
      metadata: { 'turn.correlation_id': 'turn-1-xyz', 'turn.detection_method': 'vad_endpointing', 'turn.finalization_reason': 'eot_probability', 'turn.end_of_utterance_delay_ms': 420 },
    },
    {
      id: 'o2', traceId: 't1', startTime: '2026-12-03T00:00:02Z', name: 'voice.interruption_control',
      metadata: { 'interruption.speech_id': 'sp-1', 'interruption.candidate_to_stop_ms': 180, 'interruption.detected_at': '2026-12-03T00:00:02Z', 'interruption.decided_at': '2026-12-03T00:00:02.1Z', 'interruption.stopped_at': '2026-12-03T00:00:02.18Z' },
    },
    {
      id: 'o3', traceId: 't1', startTime: '2026-12-03T00:00:03Z', name: 'voice.backchannel_detection',
      metadata: { 'backchannel.classification': 'backchannel', 'backchannel.agent_ended': false, 'backchannel.transcript_disposition': 'discarded', 'backchannel.audio_output_disposition': 'continued' },
    },
    {
      id: 'o4', traceId: 't1', startTime: '2026-12-03T00:00:04Z', name: 'voice.false_interruption_recovery',
      metadata: { 'false_interruption.speech_id': 'sp-1', 'false_interruption.resumed': true, 'false_interruption.timeout_ms': 2000, 'false_interruption.pause_to_resume_ms': 1250 },
    },
    {
      id: 'o5', traceId: 't1', startTime: '2026-12-03T00:00:20Z', name: 'voice.inactivity_detection',
      metadata: { 'inactivity.timeout_seconds': 15, 'inactivity.transitioned_to_away': true, 'inactivity.away_action': 'prompt_check_in', 'inactivity.away_action_result': 'triggered' },
    },
    {
      id: 'o6', traceId: 't1', startTime: '2026-12-03T00:00:21Z', name: 'memory.consolidation_result',
      metadata: { 'memory.status': 'ok', 'memory.saved_messages': 6, 'memory.extracted_count': 2, 'memory.added_count': 1, 'memory.updated_count': 1, 'memory.deleted_count': 0, 'memory.skipped_count': 0, 'memory.error_count': 0 },
    },
  ];
  const tel = extractVoiceTelemetry(items);
  assert.equal(tel.hasAny, true);
  assert.equal(tel.turnDetections[0].correlationId, 'turn-1-xyz');
  assert.equal(tel.interruptions[0].candidateToStopMs, 180);
  assert.equal(tel.backchannels[0].classification, 'backchannel');
  assert.equal(tel.falseInterruptions[0].pauseToResumeMs, 1250);
  assert.equal(tel.inactivities[0].transitionedToAway, true);
  assert.equal(tel.memoryConsolidations[0].added, 1);
});
