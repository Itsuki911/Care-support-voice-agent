import Link from "next/link";
import { ClipboardCheck, Settings, ShieldCheck } from "lucide-react";
import Sidebar from "../../sidebar";
import { session } from "../../sessions/demo-session";
import "../../observation-list.css";
import "./evaluator.css";

export const metadata = { title: "Evaluator Settings | Voice Agent Lab" };

const judges = ["gpt-4o-mini", "gpt-4o"];
const metrics = [
  { id: "relevancy", label: "Answer Relevancy", input: "Query & response", threshold: "0.75" },
  { id: "completion", label: "Task Completion", input: "Transcript & expected outcome", threshold: "0.80" },
  { id: "faithfulness", label: "Faithfulness", input: "Response & retrieved context", threshold: "0.80" },
  { id: "context", label: "Context Relevancy", input: "Query & retrieved context", threshold: "0.70" },
];

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function EvaluatorPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const review = params.review === "1";
  const judge = judges.find((option) => option === params.judge) ?? judges[0];
  const automatic = !review || params.automatic === "1";
  const requested = typeof params.metric === "string" ? [params.metric] : params.metric ?? [];
  const selections = metrics.map((metric) => {
    const raw = params[metric.id];
    const enabled = !review || requested.includes(metric.id);
    const value = review && typeof raw === "string" ? raw : metric.threshold;
    const valid = /^(?:0(?:\.\d{1,2})?|1(?:\.0{1,2})?)$/.test(value);
    return { ...metric, value, enabled, valid };
  });
  const errors = selections.filter((metric) => metric.enabled && !metric.valid);
  const changes = selections.filter((metric) => !metric.enabled || Number(metric.value) !== Number(metric.threshold));

  return <div className="shell">
    <Sidebar section="evaluator-config" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><Settings size={24} /></span><div>
          <h1>Evaluator Settings</h1><p>Configure DeepEval judge model and quality metrics.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <div className="evaluator-grid">
          <form key={JSON.stringify([review, judge, automatic, selections])} action="/config/evaluator" className="evaluator-stack">
            <input type="hidden" name="review" value="1" />
            <section className="card panel">
              <div className="panel-heading"><h2>Judge Configuration</h2><Link href="/evaluators/monitoring">Eval Monitoring →</Link></div>
              <div className="observation-filters">
                <label>Judge Model<select name="judge" defaultValue={judge}>{judges.map((option) => <option key={option}>{option}</option>)}</select></label>
              </div>
              <label className="evaluator-toggle"><input type="checkbox" name="automatic" value="1" defaultChecked={automatic} /> Run automatic evaluation after each session</label>
            </section>
            <section className="card panel">
              <h2>Metrics</h2>
              <div className="table-wrap"><table aria-label="Metric configuration">
                <thead><tr><th scope="col">Metric</th><th scope="col">Required Inputs</th><th scope="col">Enabled</th><th scope="col">Pass Threshold</th></tr></thead>
                <tbody>{selections.map(({ id, label, input, value, enabled, valid }) => <tr key={id}>
                  <td>{label}</td><td>{input}</td>
                  <td><input aria-label={`Enable ${label}`} type="checkbox" name="metric" value={id} defaultChecked={enabled} /></td>
                  <td><input aria-label={`Pass threshold for ${label}`} aria-invalid={enabled && !valid} type="number" name={id} min="0" max="1" step="0.01" defaultValue={value} /></td>
                </tr>)}</tbody>
              </table></div>
              <p className="evaluator-caption"><ShieldCheck size={16} /> Approval violation check is mandatory and locked.</p>
              <div className="observation-filter-actions evaluator-actions"><button type="submit"><ClipboardCheck size={16} /> Preview Changes</button><Link href="/config/evaluator">Reset</Link></div>
            </section>
          </form>
          <section className="card panel">
            <h2>Draft Preview</h2>
            <p className="evaluator-caption">Baseline sample: {session.evaluatorConfig}.</p>
            {errors.length > 0 ? <p role="alert">Thresholds must be between 0 and 1 (up to 2 decimal places).</p> : review ? <>
              <dl className="evaluator-summary">
                <div><dt>Judge Model</dt><dd>{judge === judges[0] ? judge : `${judges[0]} → ${judge}`}</dd></div>
                <div><dt>Auto Evaluation</dt><dd>{automatic ? "Enabled" : "Enabled → Disabled"}</dd></div>
                {changes.map(({ id, label, threshold, value, enabled }) => <div key={id}><dt>{label}</dt><dd>{enabled ? `${threshold} → ${value}` : "Enabled → Disabled"}</dd></div>)}
              </dl>
              {changes.length === 0 && judge === judges[0] && automatic && <p>No changes detected.</p>}
            </> : <p>Click &ldquo;Preview Changes&rdquo; to inspect differences.</p>}
            <p className="evaluator-caption">Preview only. Live config persistence is not connected yet.</p>
          </section>
        </div>
      </div>
    </main>
  </div>;
}
