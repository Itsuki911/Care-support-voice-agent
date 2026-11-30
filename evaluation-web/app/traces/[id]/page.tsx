import Sidebar from "../../sidebar";
import { getObservations, getScores, groupTraces, scoreTrace, selectedRange } from "../../real-data";
import { getAnnotations, getSessionConversations } from "../../trace-session-data";
import LiveTraceView from "./live-trace-view";
import "../../observation-list.css";
import "./trace.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "トレース詳細 | Voice Agent Lab" };

export default async function TracePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const range = await selectedRange();
  const [observations, scores, annotations] = await Promise.all([
    getObservations(range, { traceId: id }),
    getScores(range, true),
    getAnnotations({ targetType: "trace", targetId: id }),
  ]);
  const trace = groupTraces(observations.data).find((t) => t.id === id);
  const relevantScores = scores.data.filter((s) => scoreTrace(s) === id);
  const conversation = await getSessionConversations(trace?.sessionId);

  return (
    <div className="shell">
      <Sidebar section="traces" />
      <LiveTraceView
        traceId={id}
        sessionId={trace?.sessionId}
        obsSource={observations.source}
        scoreSource={scores.source}
        model={trace?.model || "N/A"}
        totalCost={trace?.cost ?? null}
        spans={trace?.items ?? []}
        scores={relevantScores}
        conversation={conversation}
        annotations={annotations}
      />
    </div>
  );
}
