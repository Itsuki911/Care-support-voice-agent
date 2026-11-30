"use client";

import { useState } from "react";
import { MessageSquarePlus } from "lucide-react";
import { submitAnnotation } from "./actions";
import type { AnnotationRecord } from "../trace-session-data";

const PRESET_LABELS = ["回答品質", "音声自然さ", "ツール承認", "根拠・RAG", "言語切替", "要修正", "良好"];

function formatJst(iso: string | null): string {
  if (!iso) return "N/A";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    dateStyle: "short",
    timeStyle: "medium",
  }).format(d);
}

type Props = {
  targetType: "session" | "trace" | "span" | "finding" | "metric_result" | "evaluation";
  targetId: string;
  initialItems: AnnotationRecord[];
  title?: string;
};

export default function InlineAnnotationBox({
  targetType,
  targetId,
  initialItems,
  title = "アノテーションを追加",
}: Props) {
  const [items, setItems] = useState<AnnotationRecord[]>(initialItems);
  const [label, setLabel] = useState("回答品質");
  const [state, setState] = useState("確認中");
  const [manualScore, setManualScore] = useState("");
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!comment.trim()) {
      setMsg("レビューコメントを入力してください。");
      return;
    }
    setSaving(true);
    setMsg(null);
    try {
      const scoreNum = manualScore.trim() !== "" ? Number(manualScore) : null;
      const created = await submitAnnotation({
        target_type: targetType,
        target_id: targetId,
        label,
        state,
        manual_score: scoreNum !== null && Number.isFinite(scoreNum) ? scoreNum : null,
        comment: comment.trim(),
      });
      setItems((prev) => [created, ...prev]);
      setComment("");
      setManualScore("");
      setMsg("Supabase にアノテーションを保存しました。");
    } catch (err) {
      setMsg(`保存に失敗しました: ${err instanceof Error ? err.message : "不明なエラー"}`);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div style={{ display: "grid", gap: "12px" }}>
      <form
        onSubmit={onSubmit}
        style={{
          display: "grid",
          gap: "10px",
          padding: "12px",
          background: "#f7f9fc",
          borderRadius: "10px",
          border: "1px solid #e2eaf4",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
          <strong style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "0.92rem" }}>
            <MessageSquarePlus size={16} /> {title}
          </strong>
          <small style={{ color: "#5f7088" }}>
            対象: <code>{targetType}</code> / <code>{targetId}</code>
          </small>
        </div>

        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
          <label style={{ display: "grid", gap: "4px", fontSize: "0.84rem" }}>
            ラベル
            <select value={label} onChange={(e) => setLabel(e.target.value)}>
              {PRESET_LABELS.map((opt) => (
                <option key={opt} value={opt}>{opt}</option>
              ))}
            </select>
          </label>
          <label style={{ display: "grid", gap: "4px", fontSize: "0.84rem" }}>
            レビュー状態
            <select value={state} onChange={(e) => setState(e.target.value)}>
              <option value="未確認">未確認</option>
              <option value="確認中">確認中</option>
              <option value="対応済み">対応済み</option>
              <option value="再検証">再検証</option>
            </select>
          </label>
          <label style={{ display: "grid", gap: "4px", fontSize: "0.84rem" }}>
            手動スコア（任意 0〜1）
            <input
              type="number"
              step="0.05"
              min="0"
              max="1"
              placeholder="例: 0.85"
              value={manualScore}
              onChange={(e) => setManualScore(e.target.value)}
              style={{ width: "110px" }}
            />
          </label>
        </div>

        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
          <input
            type="text"
            placeholder="気付き・改善メモ・レビューコメントを入力..."
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            style={{ flex: "1 1 280px", padding: "8px 10px", borderRadius: "8px", border: "1px solid #cbd7e6" }}
          />
          <button
            type="submit"
            disabled={saving}
            style={{
              padding: "8px 14px",
              borderRadius: "8px",
              border: "none",
              background: "#1c6ef2",
              color: "#fff",
              fontWeight: 600,
              cursor: saving ? "wait" : "pointer",
            }}
          >
            {saving ? "保存中..." : "この場で保存"}
          </button>
        </div>
        {msg && <span style={{ fontSize: "0.84rem", color: "#205081" }}>{msg}</span>}
      </form>

      {items.length > 0 ? (
        <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "8px" }}>
          {items.map((a) => (
            <li
              key={a.id}
              style={{
                padding: "10px 12px",
                borderRadius: "8px",
                border: "1px solid #e6ecf5",
                background: "#fff",
              }}
            >
              <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap", fontSize: "0.84rem" }}>
                <span className="status" data-review={a.state}>{a.state}</span>
                {a.label && <strong>{a.label}</strong>}
                {a.manual_score !== null && <span>手動スコア: {a.manual_score.toFixed(2)}</span>}
                <span style={{ color: "#5f7088" }}>{a.actor} · {formatJst(a.created_at)} JST</span>
              </div>
              <p style={{ margin: "6px 0 0", fontSize: "0.9rem" }}>{a.comment}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p style={{ margin: 0, fontSize: "0.86rem", color: "#5f7088" }}>まだアノテーションは登録されていません。</p>
      )}
    </div>
  );
}
