import Link from "next/link";
import { Database } from "lucide-react";
import Sidebar from "../../sidebar";
import DatasetDetail from "../dataset-detail";
import "../../observation-list.css";
import "../datasets.css";

export const metadata = { title: "Dataset Detail | Voice Agent Lab" };

export default async function DatasetPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ import?: string; builder?: string }>;
}) {
  const { id } = await params;
  const query = await searchParams;
  const importing = query.import === "1";
  const builder = query.builder === "1";
  return (
    <div className="shell">
      <Sidebar section="datasets" />
      <main className="observation-list studio">
        <header>
          <div className="heading">
            <span className="home"><Database size={22} /></span>
            <div>
              <Link href="/datasets" style={{ fontSize: 12.5 }}>← Datasets</Link>
              <h1>Dataset Detail</h1>
            </div>
          </div>
        </header>
        <DatasetDetail id={id} importing={importing} autoInitTurn={builder} />
      </main>
    </div>
  );
}
