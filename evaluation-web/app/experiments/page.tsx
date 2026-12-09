import Link from "next/link";
import { GitCompareArrows } from "lucide-react";
import Sidebar from "../sidebar";
import "../observation-list.css";
import "./experiments.css";

export const metadata = { title: "Experiments | Voice Agent Lab" };

const experiments = [
  {
    id: "agent", label: "Agent Config A/B", mode: "Fresh agent run per condition",
    variable: "Agent Config Version", fixed: "Dataset version, Evaluator v5, Judge model",
    a: "v11", b: "v12",
    pairs: [
      { caseId: "case_01", label: "Reception hours inquiry", a: 0.8, b: 0.9 },
      { caseId: "case_02", label: "Tour booking inquiry", a: 0.7, b: 0.85 },
      { caseId: "case_03", label: "Contact directory lookup", a: null, b: 0.8 },
    ],
  },
  {
    id: "judge", label: "Judge Model Comparison", mode: "Re-score identical saved outputs",
    variable: "Judge Model", fixed: "Dataset version, Agent outputs, Metric set",
    a: "gpt-4o-mini", b: "gpt-4o",
    pairs: [
      { caseId: "case_01", label: "Reception hours inquiry", a: 0.85, b: 0.8 },
      { caseId: "case_02", label: "Tour booking inquiry", a: 0.9, b: 0.85 },
      { caseId: "case_03", label: "Contact directory lookup", a: 0.75, b: 0.75 },
    ],
  },
];

type SearchParams = Promise<{ experiment?: string | string[] }>;

function score(value: number | null) {
  return value === null ? "N/A" : value.toFixed(2);
}

function delta(a: number, b: number) {
  const change = Number((b - a).toFixed(2));
  return `${change > 0 ? "+" : ""}${change.toFixed(2)}`;
}

export default async function ExperimentsPage({ searchParams }: { searchParams: SearchParams }) {
  const { experiment } = await searchParams;
  const selected = experiments.find(({ id }) => id === experiment) ?? experiments[0];
  const paired = selected.pairs.flatMap(({ a, b }) => a === null || b === null ? [] : [{ a, b }]);
  const missing = selected.pairs.length - paired.length;
  const average = (side: "a" | "b") => paired.length ? paired.reduce((total, pair) => total + pair[side], 0) / paired.length : null;
  const averageA = average("a");
  const averageB = average("b");

  return <div className="shell">
    <Sidebar section="experiments" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><GitCompareArrows size={24} /></span><div>
          <h1>Experiments</h1><p>Compare two configurations across identical evaluation cases.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <section className="card panel">
          <h2>Comparison</h2>
          <nav className="experiment-nav" aria-label="Experiment samples">
            {experiments.map(({ id, label }) => <Link key={id} href={`/experiments?experiment=${id}`} aria-current={selected.id === id ? "page" : undefined}>{label}</Link>)}
          </nav>
          <dl className="experiment-setup">
            <div><dt>Execution Mode</dt><dd>{selected.mode}</dd></div>
            <div><dt>Changed Variable</dt><dd>{selected.variable}</dd></div>
            <div><dt>Fixed Conditions</dt><dd>{selected.fixed}</dd></div>
            <div><dt>Dataset Version</dt><dd><Link href="/datasets?q=dataset_demo_voice_v2">dataset_demo_voice_v2</Link></dd></div>
          </dl>
        </section>
        <section className="card panel">
          <div className="panel-heading"><h2>Answer Relevancy Scores</h2><span>{paired.length} / {selected.pairs.length} paired cases</span></div>
          <p className="experiment-caption">{missing} case ({(missing / selected.pairs.length * 100).toFixed(1)}%) missing A or B. Averages are computed on paired cases only.</p>
          <div className="table-wrap"><table aria-label="Per-case A/B scores">
            <thead><tr><th scope="col">Case</th><th scope="col">A · {selected.a}</th><th scope="col">B · {selected.b}</th><th scope="col">Delta (B − A)</th></tr></thead>
            <tbody>{selected.pairs.map(({ caseId, label, a, b }) => <tr key={caseId}>
              <td>{label}<small className="experiment-case-id">{caseId}</small></td><td>{score(a)}</td><td>{score(b)}</td><td>{a === null || b === null ? "N/A" : delta(a, b)}</td>
            </tr>)}</tbody>
            <tfoot><tr><th scope="row">Paired Average</th><td>{score(averageA)}</td><td>{score(averageB)}</td><td>{averageA === null || averageB === null ? "N/A" : delta(averageA, averageB)}</td></tr></tfoot>
          </table></div>
          <p className="experiment-caption">Sample synthetic comparison. Live experiment execution is not connected yet.</p>
        </section>
      </div>
    </main>
  </div>;
}
