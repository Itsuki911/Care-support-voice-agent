import InsightsView from "./insights-view";
import "./insights.css";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Insights | Voice Agent Lab",
  description: "Langfuse Topics による4観点分類・可視化・AI要約と改善提案",
};

export default function InsightsPage() {
  return <InsightsView />;
}
