import type { Observation } from "./real-data";
import type { ConversationTurn } from "./trace-session-data";
import { observationCost } from "./observation-metrics";

export function conversationMetrics(message: ConversationTurn, messages: ConversationTurn[], spans: Observation[], traceId: string) {
  const byId = new Map(spans.map(s => [s.id, s]));
  function agentTurn(m: ConversationTurn): Observation | undefined {
    if (m.role !== "assistant" || m.trace_id !== traceId || !m.trace_span_id) return undefined;
    let span = byId.get(m.trace_span_id);
    const seen = new Set<string>();
    while (span && span.name !== "agent_turn" && !seen.has(span.id)) {
      seen.add(span.id);
      span = span.parentObservationId ? byId.get(span.parentObservationId) : undefined;
    }
    return span?.name === "agent_turn" ? span : undefined;
  }
  const turn = agentTurn(message);
  if (!turn || messages.filter(m => agentTurn(m)?.id === turn.id).length !== 1) return null;
  const requests = spans.filter(span => {
    if (span.name !== "llm_request" || span.type !== "GENERATION") return false;
    let parent = span.parentObservationId;
    const seen = new Set<string>();
    while (parent && !seen.has(parent)) {
      if (parent === turn.id) return true;
      seen.add(parent);
      parent = byId.get(parent)?.parentObservationId;
    }
    return false;
  });
  const costs = requests.map(observationCost).filter((n): n is number => n !== null);
  const tokens = requests.map(s => s.outputUsage).filter((n): n is number => typeof n === "number" && Number.isFinite(n) && n >= 0);
  return { tokens: tokens.length ? tokens.reduce((a, b) => a + b, 0) : null,
    cost: costs.length ? costs.reduce((a, b) => a + b, 0) : null,
    duration: typeof turn.latency === "number" && Number.isFinite(turn.latency) ? turn.latency : null };
}
