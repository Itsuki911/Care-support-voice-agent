import type { Observation } from "./real-data";

export type ObservationTreeNode = {
  obs: Observation;
  depth: number;
  orphan: boolean;
  childCount: number;
  turnCorrelationId: string | null;
};

export type ObservationTreeSummary = {
  nodes: ObservationTreeNode[];
  rootCount: number;
  orphanCount: number;
  maxDepth: number;
};

function readMeta(obs: Observation, ...keys: string[]): unknown {
  const meta = obs.metadata;
  if (!meta || typeof meta !== "object") return undefined;
  const attrs = (meta.attributes && typeof meta.attributes === "object"
    ? (meta.attributes as Record<string, unknown>)
    : null);
  for (const key of keys) {
    if (key in meta && meta[key] !== undefined && meta[key] !== null) return meta[key];
    const flatAttr = `attributes.${key}`;
    if (flatAttr in meta && meta[flatAttr] !== undefined && meta[flatAttr] !== null) return meta[flatAttr];
    if (attrs && key in attrs && attrs[key] !== undefined && attrs[key] !== null) return attrs[key];
    const prefixed = `langfuse.observation.metadata.${key}`;
    if (prefixed in meta && meta[prefixed] !== undefined && meta[prefixed] !== null) return meta[prefixed];
    const flatPrefixed = `attributes.${prefixed}`;
    if (flatPrefixed in meta && meta[flatPrefixed] !== undefined && meta[flatPrefixed] !== null) return meta[flatPrefixed];
    if (attrs && prefixed in attrs && attrs[prefixed] !== undefined && attrs[prefixed] !== null) return attrs[prefixed];
  }
  return undefined;
}

function asStr(v: unknown): string | null {
  if (typeof v === "string" && v.trim()) return v.trim();
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  return null;
}

function asNum(v: unknown): number | null {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function asBool(v: unknown): boolean | null {
  if (typeof v === "boolean") return v;
  if (v === "true") return true;
  if (v === "false") return false;
  return null;
}

export function buildObservationTree(items: Observation[]): ObservationTreeSummary {
  const sorted = [...items].sort((a, b) => a.startTime.localeCompare(b.startTime));
  const byId = new Map<string, Observation>();
  for (const o of sorted) byId.set(o.id, o);

  const children = new Map<string, Observation[]>();
  const roots: { obs: Observation; orphan: boolean }[] = [];

  for (const o of sorted) {
    const parentId = o.parentObservationId;
    if (parentId && parentId !== o.id && byId.has(parentId)) {
      const list = children.get(parentId) || [];
      list.push(o);
      children.set(parentId, list);
    } else {
      roots.push({ obs: o, orphan: Boolean(parentId && parentId !== o.id) });
    }
  }

  const nodes: ObservationTreeNode[] = [];
  const visited = new Set<string>();
  let maxDepth = 0;

  const visit = (obs: Observation, depth: number, orphan: boolean) => {
    if (visited.has(obs.id)) return;
    visited.add(obs.id);
    if (depth > maxDepth) maxDepth = depth;
    const kids = children.get(obs.id) || [];
    const corr = asStr(readMeta(obs, "turn.correlation_id", "turn_id", "lk.speech_id"));
    nodes.push({ obs, depth, orphan, childCount: kids.length, turnCorrelationId: corr });
    for (const child of kids) {
      visit(child, depth + 1, false);
    }
  };

  for (const r of roots) visit(r.obs, 0, r.orphan);
  // Safety net in case of parent cycle
  for (const o of sorted) {
    if (!visited.has(o.id)) visit(o, 0, true);
  }

  return {
    nodes,
    rootCount: roots.filter((r) => !r.orphan).length,
    orphanCount: roots.filter((r) => r.orphan).length,
    maxDepth,
  };
}

export type VoiceTelemetrySummary = {
  hasAny: boolean;
  turnDetections: {
    time: string;
    correlationId: string;
    method: string;
    reason: string;
    eouDelayMs: number | null;
  }[];
  interruptions: {
    time: string;
    speechId: string;
    detectedAt: string;
    decidedAt: string;
    stoppedAt: string;
    candidateToStopMs: number | null;
  }[];
  backchannels: {
    time: string;
    classification: string;
    overlapStartedAt: string;
    overlapEndedAt: string;
    agentEnded: boolean | null;
    transcriptDisposition: string;
    audioDisposition: string;
  }[];
  falseInterruptions: {
    time: string;
    speechId: string;
    resumed: boolean | null;
    pausedAt: string;
    resumedAt: string;
    timeoutMs: number | null;
    pauseToResumeMs: number | null;
  }[];
  inactivities: {
    time: string;
    timeoutSeconds: number | null;
    startedAt: string;
    expiredAt: string;
    clearedAt: string;
    transitionedToAway: boolean | null;
    awayAction: string;
    awayActionResult: string;
  }[];
  e2eLatencies: {
    time: string;
    correlationId: string;
    totalResponseMs: number | null;
    sttFinalMs: number | null;
    llmTtftMs: number | null;
    ttsTtfbMs: number | null;
    contextMessages: number | null;
    contextChars: number | null;
  }[];
  llmTerminations: { time: string; reason: string; source: string; level: string }[];
  memoryConsolidations: {
    time: string;
    status: string;
    savedMessages: number | null;
    extracted: number | null;
    added: number | null;
    updated: number | null;
    deleted: number | null;
    skipped: number | null;
    errors: number | null;
  }[];
};

export function extractVoiceTelemetry(items: Observation[]): VoiceTelemetrySummary {
  const summary: VoiceTelemetrySummary = {
    hasAny: false,
    turnDetections: [],
    interruptions: [],
    backchannels: [],
    falseInterruptions: [],
    inactivities: [],
    e2eLatencies: [],
    llmTerminations: [],
    memoryConsolidations: [],
  };

  for (const o of items) {
    const name = o.name || "";
    if (name === "voice.turn_detection") {
      summary.turnDetections.push({
        time: o.startTime,
        correlationId: asStr(readMeta(o, "turn.correlation_id", "turn_id")) || "N/A",
        method: asStr(readMeta(o, "turn.detection_method")) || "N/A",
        reason: asStr(readMeta(o, "turn.finalization_reason")) || "N/A",
        eouDelayMs: asNum(readMeta(o, "turn.end_of_utterance_delay_ms")),
      });
    } else if (name === "voice.interruption_control") {
      summary.interruptions.push({
        time: o.startTime,
        speechId: asStr(readMeta(o, "interruption.speech_id")) || "N/A",
        detectedAt: asStr(readMeta(o, "interruption.detected_at")) || "N/A",
        decidedAt: asStr(readMeta(o, "interruption.decided_at")) || "N/A",
        stoppedAt: asStr(readMeta(o, "interruption.stopped_at")) || "N/A",
        candidateToStopMs: asNum(readMeta(o, "interruption.candidate_to_stop_ms")),
      });
    } else if (name === "voice.backchannel_detection") {
      summary.backchannels.push({
        time: o.startTime,
        classification: asStr(readMeta(o, "backchannel.classification")) || "N/A",
        overlapStartedAt: asStr(readMeta(o, "backchannel.overlap_started_at")) || "N/A",
        overlapEndedAt: asStr(readMeta(o, "backchannel.overlap_ended_at")) || "N/A",
        agentEnded: asBool(readMeta(o, "backchannel.agent_ended")),
        transcriptDisposition: asStr(readMeta(o, "backchannel.transcript_disposition")) || "N/A",
        audioDisposition: asStr(readMeta(o, "backchannel.audio_output_disposition")) || "N/A",
      });
    } else if (name === "voice.false_interruption_recovery") {
      summary.falseInterruptions.push({
        time: o.startTime,
        speechId: asStr(readMeta(o, "false_interruption.speech_id")) || "N/A",
        resumed: asBool(readMeta(o, "false_interruption.resumed")),
        pausedAt: asStr(readMeta(o, "false_interruption.paused_at")) || "N/A",
        resumedAt: asStr(readMeta(o, "false_interruption.resumed_at")) || "N/A",
        timeoutMs: asNum(readMeta(o, "false_interruption.timeout_ms")),
        pauseToResumeMs: asNum(readMeta(o, "false_interruption.pause_to_resume_ms")),
      });
    } else if (name === "voice.inactivity_detection") {
      summary.inactivities.push({
        time: o.startTime,
        timeoutSeconds: asNum(readMeta(o, "inactivity.timeout_seconds")),
        startedAt: asStr(readMeta(o, "inactivity.timer_started_at")) || "N/A",
        expiredAt: asStr(readMeta(o, "inactivity.expired_at")) || "—",
        clearedAt: asStr(readMeta(o, "inactivity.cleared_at")) || "—",
        transitionedToAway: asBool(readMeta(o, "inactivity.transitioned_to_away")),
        awayAction: asStr(readMeta(o, "inactivity.away_action")) || "none",
        awayActionResult: asStr(readMeta(o, "inactivity.away_action_result")) || "none",
      });
    } else if (name === "voice.e2e_latency") {
      summary.e2eLatencies.push({
        time: o.startTime,
        correlationId: asStr(readMeta(o, "turn.correlation_id", "turn_id")) || "N/A",
        totalResponseMs: asNum(readMeta(o, "e2e.total_response_ms")),
        sttFinalMs: asNum(readMeta(o, "e2e.stt_final_ms")),
        llmTtftMs: asNum(readMeta(o, "e2e.llm_ttft_ms")),
        ttsTtfbMs: asNum(readMeta(o, "e2e.tts_ttfb_ms")),
        contextMessages: asNum(readMeta(o, "context.message_count")),
        contextChars: asNum(readMeta(o, "context.total_chars")),
      });
    } else if (name === "llm.termination" || name === "session_error") {
      const reason = asStr(readMeta(o, "llm.termination.reason", "error.termination_reason"));
      if (reason) {
        summary.llmTerminations.push({
          time: o.startTime,
          reason,
          source: asStr(readMeta(o, "llm.termination.source")) || name,
          level: o.level || "DEFAULT",
        });
      }
    } else if (name === "memory.consolidation_result") {
      summary.memoryConsolidations.push({
        time: o.startTime,
        status: asStr(readMeta(o, "memory.status")) || "N/A",
        savedMessages: asNum(readMeta(o, "memory.saved_messages")),
        extracted: asNum(readMeta(o, "memory.extracted_count")),
        added: asNum(readMeta(o, "memory.added_count")),
        updated: asNum(readMeta(o, "memory.updated_count")),
        deleted: asNum(readMeta(o, "memory.deleted_count")),
        skipped: asNum(readMeta(o, "memory.skipped_count")),
        errors: asNum(readMeta(o, "memory.error_count")),
      });
    }
  }

  summary.hasAny =
    summary.turnDetections.length > 0 ||
    summary.interruptions.length > 0 ||
    summary.backchannels.length > 0 ||
    summary.falseInterruptions.length > 0 ||
    summary.inactivities.length > 0 ||
    summary.e2eLatencies.length > 0 ||
    summary.llmTerminations.length > 0 ||
    summary.memoryConsolidations.length > 0;

  return summary;
}
