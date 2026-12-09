"use client";

import {
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import type { ProjectionMeta, ScatterPoint } from "../types";

const PALETTE = [
  "#2463eb",
  "#0d9488",
  "#7c3aed",
  "#d97706",
  "#e11d48",
  "#0284c7",
  "#4f46e5",
  "#059669",
  "#b45309",
  "#64748b",
];

export default function TopicScatter({
  points,
  projection,
  selectedTopicId,
  onSelectTrace,
}: {
  points: ScatterPoint[];
  projection: ProjectionMeta;
  selectedTopicId: string | null;
  onSelectTrace: (traceId: string) => void;
}) {
  if (projection.coordinate_source === "unavailable" || !points.length) {
    return (
      <div className="empty-state">
        <p><strong>Scatter plot unavailable (use Treemap)</strong></p>
        <p>{projection.reason || "Coordinates are unavailable or sample size is insufficient."}</p>
      </div>
    );
  }

  const filteredPoints = selectedTopicId
    ? points.filter((p) => p.topic_id === selectedTopicId)
    : points;

  const grouped = new Map<string, ScatterPoint[]>();
  for (const pt of filteredPoints) {
    const key = pt.topic_label || "Unassigned";
    const list = grouped.get(key) || [];
    list.push(pt);
    grouped.set(key, list);
  }

  const entries = [...grouped.entries()].slice(0, 12);

  return (
    <div>
      <div className="meta-strip" style={{ marginBottom: 8 }}>
        <span className={`badge ${projection.coordinate_source === "native" ? "ok" : "warn"}`}>
          {projection.coordinate_source === "native"
            ? "Coordinates: Langfuse Native"
            : "Coordinates: Local Projection (Embedding + UMAP)"}
        </span>
        {projection.embedding_model && <span>Embedding: {projection.embedding_model}</span>}
        {projection.sampled && (
          <span className="badge neutral">
            Sampled display: {projection.displayed_points} / {projection.total_points} (aggregated on all)
          </span>
        )}
      </div>
      {projection.coordinate_source === "local_umap" && (
        <p style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 8 }}>
          {projection.reason}
        </p>
      )}
      <div className="chart-box" role="img" aria-label="2D Topic Scatter Plot">
        <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 640, height: 340 }}>
          <ScatterChart margin={{ top: 10, right: 20, bottom: 10, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis type="number" dataKey="x" name="Dim 1" tick={{ fontSize: 11 }} />
            <YAxis type="number" dataKey="y" name="Dim 2" tick={{ fontSize: 11 }} />
            <ZAxis range={[55, 55]} />
            <Tooltip
              cursor={{ strokeDasharray: "3 3" }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const pt = payload[0].payload as ScatterPoint;
                return (
                  <div
                    style={{
                      background: "#fff",
                      border: "1px solid #cbd5e1",
                      borderRadius: 8,
                      padding: "8px 10px",
                      fontSize: 12,
                      maxWidth: 280,
                      boxShadow: "0 4px 12px rgba(15, 23, 42, 0.12)",
                    }}
                  >
                    <div><strong>{pt.topic_label}</strong></div>
                    <div style={{ color: "#465670", marginTop: 2 }}>Trace: {pt.trace_id}</div>
                    {pt.summary_excerpt && (
                      <div style={{ marginTop: 4, lineHeight: 1.4 }}>{pt.summary_excerpt}</div>
                    )}
                    <div style={{ marginTop: 4, color: "var(--accent)" }}>Click to inspect redacted details</div>
                  </div>
                );
              }}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {entries.map(([label, pts], idx) => (
              <Scatter
                key={label}
                name={label}
                data={pts}
                fill={PALETTE[idx % PALETTE.length]}
                isAnimationActive={false}
                onClick={(node: unknown) => {
                  const pt = node as ScatterPoint | undefined;
                  if (pt?.trace_id) onSelectTrace(pt.trace_id);
                }}
              />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
