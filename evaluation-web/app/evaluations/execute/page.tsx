import Link from "next/link";
import Sidebar from "../../sidebar";
import ExecuteView from "./execute-view";
import "../../observation-list.css";
import "../../datasets/datasets.css";

export const metadata = { title: "Run Evaluation | Voice Agent Lab" };
export default async function ExecutePage({ searchParams }: { searchParams: Promise<{ version?: string; run?: string }> }) {
  const { version, run } = await searchParams;
  return <div className="shell">
    <Sidebar section="evaluations" />
    <main className="observation-list studio">
      <header><div><Link href="/evaluations">← Evaluations</Link><h1>{run ? "Evaluation Run" : "Run Evaluation"}</h1></div></header>
      <ExecuteView key={run ?? version ?? "select"} versionId={version} runId={run} />
    </main>
  </div>;
}
