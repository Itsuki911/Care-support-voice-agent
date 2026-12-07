import InsightsView from "./insights-view";
import "./insights.css";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Insights | Voice Agent Lab",
  description: "Conversation clustering, topic visualization, and AI recommendations powered by Langfuse Topics",
};

export default function InsightsPage() {
  return <InsightsView />;
}
