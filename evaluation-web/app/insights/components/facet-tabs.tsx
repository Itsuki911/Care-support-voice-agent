"use client";

import type { CanonicalFacet, FacetResult } from "../types";

const FACET_META: { id: CanonicalFacet; label: string; desc: string }[] = [
  { id: "intent", label: "Intent", desc: "User goals and requests" },
  { id: "sentiment", label: "Sentiment", desc: "Observed user sentiment and tone" },
  { id: "outcome", label: "Outcome", desc: "Task completion status" },
  { id: "issues", label: "Issues", desc: "Conversation and agent issues" },
];

export default function FacetTabs({
  activeFacet,
  onSelectFacet,
  chartMode,
  onSelectChartMode,
  facets,
  showRecommendations,
  recommendationCount,
  onToggleRecommendations,
}: {
  activeFacet: CanonicalFacet;
  onSelectFacet: (facet: CanonicalFacet) => void;
  chartMode: "treemap" | "scatter";
  onSelectChartMode: (mode: "treemap" | "scatter") => void;
  facets: Record<string, FacetResult>;
  showRecommendations?: boolean;
  recommendationCount?: number;
  onToggleRecommendations?: () => void;
}) {
  return (
    <div className="viz-header">
      <div className="tabs" role="tablist" aria-label="Topic facets">
        {FACET_META.map((item) => {
          const fr = facets[item.id];
          const countLabel = fr ? ` (${fr.assigned_trace_count}/${fr.valid_trace_count})` : "";
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={activeFacet === item.id}
              aria-pressed={activeFacet === item.id}
              title={item.desc}
              onClick={() => onSelectFacet(item.id)}
            >
              {item.label}
              {countLabel}
            </button>
          );
        })}
      </div>
      <div className="tabs" role="group" aria-label="Chart view">
        <button
          type="button"
          aria-pressed={chartMode === "treemap"}
          onClick={() => onSelectChartMode("treemap")}
        >
          Treemap
        </button>
        <button
          type="button"
          aria-pressed={chartMode === "scatter"}
          onClick={() => onSelectChartMode("scatter")}
        >
          Scatter
        </button>
        {onToggleRecommendations && (
          <button
            type="button"
            aria-pressed={Boolean(showRecommendations)}
            onClick={onToggleRecommendations}
          >
            Recommendations ({recommendationCount ?? 0})
          </button>
        )}
      </div>
    </div>
  );
}
