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
  hideTargetMeta?: boolean;
};

export default function InlineAnnotationBox({
  targetType,
  targetId,
  initialItems,
  title = "アノテーションを追加",
  hideTargetMeta = false,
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
    <div className="annotation-box">
      <form onSubmit={onSubmit} className="annotation-form">
        <div className="annotation-form-head">
          <strong className="annotation-form-title">
            <MessageSquarePlus size={16} /> {title}
          </strong>
          {!hideTargetMeta && (
            <small className="annotation-target-meta">
              対象: <code>{targetType}</code> / <code>{targetId}</code>
            </small>
          )}
        </div>

        <div className="annotation-fields">
          <label className="annotation-field">
            ラベル
            <select value={label} onChange={(e) => setLabel(e.target.value)}>
              {PRESET_LABELS.map((opt) => (
                <option key={opt} value={opt}>{opt}</option>
              ))}
            </select>
          </label>
          <label className="annotation-field">
            レビュー状態
            <select value={state} onChange={(e) => setState(e.target.value)}>
              <option value="未確認">未確認</option>
              <option value="確認中">確認中</option>
              <option value="対応済み">対応済み</option>
              <option value="再検証">再検証</option>
            </select>
          </label>
          <label className="annotation-field">
            手動スコア（任意 0〜1）
            <input
              type="number"
              step="0.05"
              min="0"
              max="1"
              placeholder="例: 0.85"
              value={manualScore}
              onChange={(e) => setManualScore(e.target.value)}
              className="annotation-score-input"
            />
          </label>
        </div>

        <div className="annotation-comment-row">
          <input
            type="text"
            placeholder="気付き・改善メモ・レビューコメントを入力..."
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            className="annotation-comment-input"
          />
          <button type="submit" disabled={saving} className="annotation-submit">
            {saving ? "保存中..." : "この場で保存"}
          </button>
        </div>
        {msg && <span className="annotation-msg">{msg}</span>}
      </form>

      {items.length > 0 ? (
        <ul className="annotation-list">
          {items.map((a) => (
            <li key={a.id} className="annotation-item">
              <div className="annotation-item-meta">
                <span className="status" data-review={a.state}>{a.state}</span>
                {a.label && <strong>{a.label}</strong>}
                {a.manual_score !== null && <span>手動スコア: {a.manual_score.toFixed(2)}</span>}
                <span className="annotation-item-actor">{a.actor} · {formatJst(a.created_at)} JST</span>
              </div>
              <p className="annotation-item-comment">{a.comment}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="annotation-empty">まだアノテーションは登録されていません。</p>
      )}
    </div>
  );
}
