"use client";

import { useState } from "react";
import { MessageSquarePlus } from "lucide-react";
import { submitAnnotation } from "./actions";
import type { AnnotationRecord } from "../trace-session-data";

const PRESET_LABELS = ["Response Quality", "Voice Naturalness", "Tool Approval", "RAG / Grounding", "Language Switching", "Needs Fix", "Good"];

const STATE_OPTIONS = [
  { value: "未確認", label: "Unreviewed" },
  { value: "確認中", label: "In Review" },
  { value: "対応済み", label: "Resolved" },
  { value: "再検証", label: "Re-verify" },
];

function stateLabel(s: string): string {
  return STATE_OPTIONS.find((o) => o.value === s)?.label ?? s;
}

function formatJst(iso: string | null): string {
  if (!iso) return "N/A";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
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
  title = "Add Annotation",
  hideTargetMeta = false,
}: Props) {
  const [items, setItems] = useState<AnnotationRecord[]>(initialItems);
  const [label, setLabel] = useState("Response Quality");
  const [state, setState] = useState("確認中");
  const [manualScore, setManualScore] = useState("");
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!comment.trim()) {
      setMsg("Please enter a review comment.");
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
      setMsg("Annotation saved.");
    } catch (err) {
      setMsg(`Failed to save: ${err instanceof Error ? err.message : "Unknown error"}`);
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
              Target: <code>{targetType}</code> / <code>{targetId}</code>
            </small>
          )}
        </div>

        <div className="annotation-fields">
          <label className="annotation-field">
            Label
            <select value={label} onChange={(e) => setLabel(e.target.value)}>
              {PRESET_LABELS.map((opt) => (
                <option key={opt} value={opt}>{opt}</option>
              ))}
            </select>
          </label>
          <label className="annotation-field">
            Status
            <select value={state} onChange={(e) => setState(e.target.value)}>
              {STATE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </label>
          <label className="annotation-field">
            Manual Score (0–1, optional)
            <input
              type="number"
              step="0.05"
              min="0"
              max="1"
              placeholder="e.g. 0.85"
              value={manualScore}
              onChange={(e) => setManualScore(e.target.value)}
              className="annotation-score-input"
            />
          </label>
        </div>

        <div className="annotation-comment-row">
          <input
            type="text"
            placeholder="Write an observation, issue note, or review comment…"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            className="annotation-comment-input"
          />
          <button type="submit" disabled={saving} className="annotation-submit">
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
        {msg && <span className="annotation-msg">{msg}</span>}
      </form>

      {items.length > 0 ? (
        <ul className="annotation-list">
          {items.map((a) => (
            <li key={a.id} className="annotation-item">
              <div className="annotation-item-meta">
                <span className="status" data-review={a.state}>{stateLabel(a.state)}</span>
                {a.label && <strong>{a.label}</strong>}
                {a.manual_score !== null && <span>Manual Score: {a.manual_score.toFixed(2)}</span>}
                <span className="annotation-item-actor">{a.actor} · {formatJst(a.created_at)} JST</span>
              </div>
              <p className="annotation-item-comment">{a.comment}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="annotation-empty">No annotations recorded yet.</p>
      )}
    </div>
  );
}
