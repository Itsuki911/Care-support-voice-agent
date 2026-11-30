import Link from "next/link";
import { Bot, MessageCircle, UserRound } from "lucide-react";
import Sidebar from "../../sidebar";
import InlineAnnotationBox from "../../annotations/inline-annotation-box";
import { avg, getObservations, getScores, groupTraces, jst, scoreTrace, selectedRange, usd } from "../../real-data";
import { getAnnotations, getSessionConversations } from "../../trace-session-data";
import "../../observation-list.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "セッション詳細 | Voice Agent Lab" };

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
            <h1>セッション詳細</h1>
            <p>{id}</p>
          </div>
        </header>
        <div className="content">
          <section className="card panel">
            <p>
              評価平均: {average?.toFixed(2) ?? "N/A"} · トレース: {traces.length} 件 · ユーザー {conversation.messages.filter(m => m.role === "user").length} · アシスタント {conversation.messages.filter(m => m.role === "assistant").length}
            </p>
            <Link href="/sessions">← セッション一覧</Link>
          </section>

          {/* 実際の会話ログ */}
          <section className="card panel">
            <details>
            <summary className="panel-heading" style={{ cursor: "pointer" }}>
              <h2 style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                <MessageCircle size={18} /> 実際の会話ログ
              </h2>
              <span>ユーザー {conversation.messages.filter(m => m.role === "user").length} · アシスタント {conversation.messages.filter(m => m.role === "assistant").length}</span>
            </summary>
            {conversation.messages.length > 0 ? (
              <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "10px" }}>
                {conversation.messages.map((m) => {
                  const isUser = m.role === "user";
                  return (
                    <li
                      key={m.id}
                      style={{
                        padding: "10px 12px",
                        borderRadius: "10px",
                        background: isUser ? "#f0f6ff" : "#f8fafc",
                        border: "1px solid #e2eaf4",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem", color: "#4d6078", marginBottom: "4px" }}>
                        <strong style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                          {isUser ? <UserRound size={14} /> : <Bot size={14} />}
                          {isUser ? "ユーザー" : m.role === "assistant" ? "アシスタント" : m.role}
                        </strong>
                        <span>{jst(m.created_at)}</span>
                      </div>
                      <p style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: "0.92rem", lineHeight: 1.5 }}>{m.content}</p>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="observation-list-empty">
                このセッションの会話ログが見つかりませんでした。
              </p>
            )}
            </details>
          </section>

          {/* トレース一覧 */}
          <section className="card panel">
            <h2>トレース</h2>
            {traces.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>開始日時（JST）</th>
                      <th>モデル</th>
                      <th>スパン</th>
                      <th>計測コスト小計</th>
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
              <p>{observations.source === "取得失敗" ? "観測データを取得できません。" : "観測データがありません。"}</p>
            )}
          </section>

          {/* 記録済み評価 */}
          <section className="card panel">
            <h2>記録済み評価</h2>
            {relevant.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>日時（JST）</th>
                      <th>指標</th>
                      <th>スコア</th>
                      <th>判定</th>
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
              <p>{scores.source === "取得失敗" ? "評価データを取得できません。" : "記録済み評価がありません。"}</p>
            )}
          </section>

          {/* インライン・アノテーション */}
          <section className="card panel" id="annotations">
            <div className="panel-heading">
              <h2>アノテーション（このセッション）</h2>
              <span>{annotations.length} 件</span>
            </div>
            <InlineAnnotationBox
              targetType="session"
              targetId={id}
              initialItems={annotations}
              title="このセッションにアノテーションを追加"
            />
          </section>
        </div>
      </main>
    </div>
  );
}
