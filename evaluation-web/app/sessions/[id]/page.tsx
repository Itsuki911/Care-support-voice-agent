import Link from "next/link";
import { Bot, MessageCircle, UserRound } from "lucide-react";
import Sidebar from "../../sidebar";
import InlineAnnotationBox from "../../annotations/inline-annotation-box";
import { avg, getObservations, getScores, groupTraces, jst, scoreTrace, selectedRange, usd } from "../../real-data";
import { getAnnotations, getSessionConversations } from "../../trace-session-data";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Session Details | Voice Agent Lab" };

export default async function SessionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const range = await selectedRange();
  const [observations, scores, conversation, annotations] = await Promise.all([
    getObservations(range, { sessionId: id }),
    getScores(range, true),
    getSessionConversations(id),
    getAnnotations({ targetType: "session", targetId: id }),
  ]);
  const traces = groupTraces(observations.data);
  const ids = new Set(traces.map((t) => t.id));
  const relevant = scores.data.filter(
    (s) => (s.subject?.kind === "session" && s.subject.id === id) || ids.has(scoreTrace(s) || "")
  );
  const average = avg(relevant.map((s) => s.value));

  return (
    <div className="shell">
      <Sidebar section="sessions" />
      <main className="observation-list">
        <header>
          <div>
            <h1>Session Details</h1>
            <p>{id}</p>
          </div>
        </header>
        <div className="content">
          <section className="card panel">
            <p>
              Avg Score: {average?.toFixed(2) ?? "N/A"} · Traces: {traces.length} · User {conversation.messages.filter(m => m.role === "user").length} · Assistant {conversation.messages.filter(m => m.role === "assistant").length}
            </p>
            <Link href="/sessions">← Back to Sessions</Link>
          </section>

          <section className="card panel">
            <details>
              <summary className="panel-heading" style={{ cursor: "pointer" }}>
                <h2 style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                  <MessageCircle size={18} /> Conversation Transcript
                </h2>
                <span>User {conversation.messages.filter(m => m.role === "user").length} · Assistant {conversation.messages.filter(m => m.role === "assistant").length}</span>
              </summary>
              {conversation.messages.length > 0 ? (
                <ul className="conv-list">
                  {conversation.messages.map((m) => {
                    const isUser = m.role === "user";
                    return (
                      <li
                        key={m.id}
                        className={`conv-row ${isUser ? "conv-row-user" : ""}`}
                      >
                        <div className="conv-row-meta">
                          <strong className="conv-row-role">
                            {isUser ? <UserRound size={14} /> : <Bot size={14} />}
                            {isUser ? "User" : m.role === "assistant" ? "Assistant" : m.role}
                          </strong>
                          <span>{jst(m.created_at)}</span>
                        </div>
                        <p className="conv-row-body">{m.content}</p>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="observation-list-empty">
                  No conversation logs found for this session.
                </p>
              )}
            </details>
          </section>

          <section className="card panel">
            <h2>Traces</h2>
            {traces.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Trace ID</th>
                      <th>Started (JST)</th>
                      <th>Model</th>
                      <th>Spans</th>
                      <th>Measured Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {traces.map((t) => (
                      <tr key={t.id}>
                        <td>
                          <Link href={`/traces/${encodeURIComponent(t.id)}`}>{t.id}</Link>
                        </td>
                        <td>{jst(t.time)}</td>
                        <td>{t.model}</td>
                        <td>{t.items.length}</td>
                        <td>{usd(t.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>{observations.source === "取得失敗" ? "Failed to load observations." : "No observations found."}</p>
            )}
          </section>

          <section className="card panel">
            <h2>Evaluation Scores</h2>
            {relevant.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Timestamp (JST)</th>
                      <th>Metric</th>
                      <th>Score</th>
                      <th>Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {relevant.map((s) => (
                      <tr key={s.id}>
                        <td>{jst(s.timestamp)}</td>
                        <td>{s.name}</td>
                        <td>{s.value.toFixed(2)}</td>
                        <td>
                          {typeof s.metadata?.passed === "boolean"
                            ? s.metadata.passed
                              ? "PASS"
                              : "FAIL"
                            : "N/A"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>{scores.source === "取得失敗" ? "Failed to load evaluation scores." : "No evaluation scores recorded."}</p>
            )}
          </section>

          <section className="card panel" id="annotations">
            <div className="panel-heading">
              <h2>Annotations</h2>
              <span>{annotations.length}</span>
            </div>
            <InlineAnnotationBox
              targetType="session"
              targetId={id}
              initialItems={annotations}
              title="Add annotation to this session"
            />
          </section>
        </div>
      </main>
    </div>
  );
}
