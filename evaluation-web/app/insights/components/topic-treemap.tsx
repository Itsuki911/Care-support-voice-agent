"use client";

import { ResponsiveContainer, Tooltip, Treemap } from "recharts";
import type { TopicItem } from "../types";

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

type TreemapNodeProps = {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  index?: number;
  name?: string;
  size?: number;
  ratio?: number;
  topicId?: string;
  selectedTopicId: string | null;
  onSelectTopic: (topicId: string) => void;
};

function CustomTreemapCell(props: TreemapNodeProps) {
  const {
    x = 0,
    y = 0,
    width = 0,
    height = 0,
    index = 0,
    name = "",
    size = 0,
    ratio = 0,
    topicId,
    selectedTopicId,
    onSelectTopic,
  } = props;
  if (width <= 2 || height <= 2 || !topicId) return null;
  const fill = PALETTE[index % PALETTE.length];
  const isSelected = selectedTopicId === topicId;

  return (
    <g
      onClick={() => onSelectTopic(topicId)}
      style={{ cursor: "pointer" }}
    >
      <rect
        x={x}
        y={y}
        width={width}
        height={height}
        fill={fill}
        fillOpacity={selectedTopicId && !isSelected ? 0.55 : 0.9}
        stroke={isSelected ? "#0f172a" : "#ffffff"}
        strokeWidth={isSelected ? 3 : 2}
        rx={4}
      />
      {width > 72 && height > 38 && (
        <>
          <text
            x={x + 8}
            y={y + 20}
            fill="#ffffff"
            fontSize={12}
            fontWeight={700}
          >
            {name.length > Math.floor(width / 10) ? `${name.slice(0, Math.max(4, Math.floor(width / 10) - 1))}…` : name}
          </text>
          <text x={x + 8} y={y + 36} fill="#e2e8f0" fontSize={11}>
            {size} ({(ratio * 100).toFixed(1)}%)
          </text>
        </>
      )}
    </g>
  );
}

export default function TopicTreemap({
  topics,
  selectedTopicId,
  onSelectTopic,
}: {
  topics: TopicItem[];
  selectedTopicId: string | null;
  onSelectTopic: (topicId: string) => void;
}) {
  if (!topics.length) {
    return <div className="empty-state">No topics available for this facet.</div>;
  }

  const data = topics.map((t) => ({
    name: t.label,
    size: Math.max(t.trace_count, 1),
    ratio: t.ratio,
    topicId: t.topic_id,
    description: t.description,
  }));

  return (
    <div className="chart-box" role="img" aria-label="Topic distribution treemap">
      <ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 640, height: 340 }}>
        <Treemap
          data={data}
          dataKey="size"
          nameKey="name"
          isAnimationActive={false}
          content={
            <CustomTreemapCell
              selectedTopicId={selectedTopicId}
              onSelectTopic={onSelectTopic}
            />
          }
        >
          <Tooltip
            formatter={(value: unknown, _name: unknown, item: { payload?: { ratio?: number; description?: string } }) => {
              const pct = item?.payload?.ratio != null ? ` (${(item.payload.ratio * 100).toFixed(1)}%)` : "";
              return [`${value}${pct}`, "Assigned Traces"];
            }}
          />
        </Treemap>
      </ResponsiveContainer>
    </div>
  );
}
