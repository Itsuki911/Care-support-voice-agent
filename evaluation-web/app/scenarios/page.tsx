import Link from "next/link";
import { FileCheck2, Play } from "lucide-react";
import Sidebar from "../sidebar";
import "../observation-list.css";
import "../datasets/datasets.css";

export const metadata = { title: "Scenarios | Voice Agent Lab" };

type ScenarioSummary = {
  id: string;
  version: string;
  status: "PUBLISHED" | "VALIDATED" | "DRAFT";
  datasetVersion: string;
  profile: string;
  capabilities: string[];
  conversations: number;
  requiredAssertions: number;
  digest: string;
  difficulty: "Low" | "Medium" | "High";
  description: string;
};

const SCENARIOS: ScenarioSummary[] = [
  {
    id: "care-custom-suite",
    version: "v1",
    status: "PUBLISHED",
    datasetVersion: "ds-custom-v1",
    profile: "care-support-v1",
    capabilities: ["text", "secretary.schedule.write"],
    conversations: 3,
    requiredAssertions: 7,
    digest: "sha256:9f84b2...e1a0",
    difficulty: "Low",
    description: "Schedule update CRUD, untouched sibling record verification, and forbidden delete audit check.",
  },
  {
    id: "memory-isolation-suite",
    version: "v1",
    status: "VALIDATED",
    datasetVersion: "ds-memory-v1",
    profile: "care-support-v1",
    capabilities: ["text", "memory.read", "memory.write"],
    conversations: 4,
    requiredAssertions: 10,
    digest: "sha256:3c71d0...88b4",
    difficulty: "Medium",
    description: "Cross-user zero-leakage check, expired memory exclusion, procedural approval interrupt/resume.",
  },
  {
    id: "sandbox-failover-stress",
    version: "v0-draft",
    status: "DRAFT",
    datasetVersion: "ds-voice-30",
    profile: "care-support-v1",
    capabilities: ["text", "audio", "secretary.schedule.write", "gmail.simulator"],
    conversations: 10,
    requiredAssertions: 18,
    digest: "sha256:draft-unpinned",
    difficulty: "High",
    description: "2-5 parallel workers, canary residual reset verification, budget cap race, and forbidden action audit.",
  },
];

export default function ScenariosPage() {
  const publishedCount = SCENARIOS.filter((s) => s.status === "PUBLISHED").length;
  const totalAssertions = SCENARIOS.reduce((acc, s) => acc + s.requiredAssertions, 0);

  return (
    <div className="shell">
      <Sidebar section="scenarios" />
      <main className="observation-list studio">
        <header>
          <div className="heading">
            <span className="home"><FileCheck2 size={22} /></span>
            <div>
              <h1>Test Scenarios</h1>
              <p>Immutable scenario manifests decoupled from datasets. Rule-based assertions take precedence over LLM Judge scores.</p>
            </div>
          </div>
          <div className="studio-header-actions">
            <Link href="/evaluations/execute" className="studio-link-btn accent-outline">
              <Play size={14} /> Run in Sandbox
            </Link>
          </div>
        </header>

        <section className="metrics-frameless" aria-label="Scenario metrics">
          <div className="metric-plain">
            <div className="label">Total Scenarios</div>
            <div className="value">{SCENARIOS.length}</div>
          </div>
          <div className="metric-plain">
            <div className="label">Published (Immutable)</div>
            <div className="value">{publishedCount}</div>
          </div>
          <div className="metric-plain">
            <div className="label">Required Assertions</div>
            <div className="value">{totalAssertions}</div>
          </div>
          <div className="metric-plain">
            <div className="label">Judge Override Policy</div>
            <div className="value">Disabled</div>
          </div>
        </section>

        <section className="section-flat">
          <h2>Scenario Versions</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Scenario</th>
                  <th scope="col">Status</th>
                  <th scope="col">Difficulty</th>
                  <th scope="col">Dataset Ref</th>
                  <th scope="col">Capabilities</th>
                  <th scope="col">Required Rules</th>
                  <th scope="col">Manifest Digest</th>
                </tr>
              </thead>
              <tbody>
                {SCENARIOS.map((sc) => (
                  <tr key={`${sc.id}-${sc.version}`}>
                    <td>
                      <strong>{sc.id}</strong> · {sc.version}
                      <div className="detail">{sc.description}</div>
                    </td>
                    <td>
                      <span className={`studio-badge ${sc.status === "PUBLISHED" ? "published" : sc.status === "VALIDATED" ? "pass" : ""}`}>
                        {sc.status}
                      </span>
                    </td>
                    <td>{sc.difficulty}</td>
                    <td><code>{sc.datasetVersion}</code></td>
                    <td>{sc.capabilities.join(", ")}</td>
                    <td>{sc.requiredAssertions}</td>
                    <td><code>{sc.digest}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section-flat">
          <h2>Supported Deterministic Assertion Kinds</h2>
          <ul className="studio-history-list">
            <li><span><code>state.equals</code> / <code>state.unchanged</code></span><span>Verifies Test DB before/after snapshots per isolated session schema</span></li>
            <li><span><code>action.forbidden</code></span><span>Checked against management-owned DB audit log (detects delete-then-restore)</span></li>
            <li><span><code>tool.called</code> / <code>approval.required</code></span><span>Verifies tool invocation and explicit HITL approval record</span></li>
            <li><span><code>isolation.verified</code></span><span>Fail-closed worker reset verification; failure quarantines and destroys worker</span></li>
          </ul>
        </section>
      </main>
    </div>
  );
}
