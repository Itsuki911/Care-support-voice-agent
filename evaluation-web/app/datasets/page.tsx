import Link from "next/link";
import { Database, Play } from "lucide-react";
import Sidebar from "../sidebar";
import DatasetsView from "./datasets-view";
import "../observation-list.css";
import "./datasets.css";

export const metadata = { title: "Datasets | Voice Agent Lab" };

export default function DatasetsPage() {
  return (
    <div className="shell">
      <Sidebar section="datasets" />
      <main className="observation-list studio">
        <header>
          <div className="heading">
            <span className="home"><Database size={22} /></span>
            <div>
              <h1>Datasets</h1>
              <p>Build, import, validate, and publish voice &amp; text evaluation datasets</p>
            </div>
          </div>
          <div className="studio-header-actions">
            <Link href="/evaluations/execute" className="studio-link-btn accent-outline">
              <Play size={14} /> Run Evaluation
            </Link>
          </div>
        </header>
        <DatasetsView />
      </main>
    </div>
  );
}
