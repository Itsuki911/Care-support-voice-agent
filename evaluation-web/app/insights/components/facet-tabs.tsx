"use client";

import type { CanonicalFacet, FacetResult } from "../types";

const FACET_META: { id: CanonicalFacet; label: string; desc: string }[] = [
  { id: "intent", label: "Intent（意図）", desc: "ユーザーの目的" },
  { id: "sentiment", label: "Sentiment（感情）", desc: "発話から観測される感情・態度" },
  { id: "outcome", label: "Outcome（結果）", desc: "目的達成状況" },
  { id: "issues", label: "Issues（課題）", desc: "会話・Agent処理上の問題" },
];

export default function FacetTabs({
  activeFacet,
  onSelectFacet,
  chartMode,
  onSelectChartMode,
  facets,
}: {
  activeFacet: CanonicalFacet;
  onSelectFacet: (facet: CanonicalFacet) => void;
  chartMode: "treemap" | "scatter";
  onSelectChartMode: (mode: "treemap" | "scatter") => void;
  facets: Record<string, FacetResult>;
}) {
  return (
    <div className="viz-header">
      <div className="tabs" role="tablist" aria-label="4観点（Facets）">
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
      <div className="tabs" role="group" aria-label="グラフ表示切替">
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
          Scatter（散布図）
        </button>
      </div>
    </div>
  );
}
