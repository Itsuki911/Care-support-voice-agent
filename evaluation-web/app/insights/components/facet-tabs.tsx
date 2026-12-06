"use client";

import { Lightbulb } from "lucide-react";
import type { CanonicalFacet, FacetResult } from "../types";

const FACET_META: { id: CanonicalFacet; label: string; desc: string }[] = [
  { id: "intent", label: "Intent", desc: "ユーザーの目的" },
  { id: "sentiment", label: "Sentiment", desc: "発話から観測される感情・態度" },
  { id: "outcome", label: "Outcome", desc: "目的達成状況" },
  { id: "issues", label: "Issues", desc: "会話・Agent処理上の問題" },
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
  showRecommendations: boolean;
  recommendationCount: number;
  onToggleRecommendations: () => void;
}) {
  return (
    <div className="viz-toolbar">
      <div className="viz-toolbar-group tabs" role="tablist" aria-label="4観点（Facets）">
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

      <span className="viz-toolbar-divider" aria-hidden="true" />

      <div className="viz-toolbar-group tabs" role="group" aria-label="グラフ表示切替">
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
      </div>

      <div className="viz-toolbar-right">
        <button
          type="button"
          className="btn-accent-outline"
          aria-pressed={showRecommendations}
          onClick={onToggleRecommendations}
        >
          <Lightbulb size={15} />
          改善提案{recommendationCount > 0 ? ` (${recommendationCount})` : ""}
        </button>
      </div>
    </div>
  );
}
