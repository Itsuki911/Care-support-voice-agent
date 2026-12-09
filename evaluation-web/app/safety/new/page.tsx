import Link from "next/link";
import { ClipboardCheck, Shield } from "lucide-react";
import Sidebar from "../../sidebar";
import { safetyRuns } from "../demo-safety";
import "../../observation-list.css";
import "../safety.css";

export const metadata = { title: "New Safety Run | Voice Agent Lab" };

const targets = ["LLM Only", "Full Agent (Text)"];
const configVersions = ["v12", "v11"];
const frameworks = [...new Set(safetyRuns.map((run) => run.framework))];
const datasets = [...new Set(safetyRuns.map((run) => run.dataset))];
const profiles = ["Quick", "Standard", "Comprehensive"];

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

function selectOption(options: readonly string[], value: string | string[] | undefined) {
  return options.find((option) => option === value) ?? options[0];
}

export default async function NewSafetyRunPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const review = params.review === "1";
  const target = selectOption(targets, params.target);
  const version = selectOption(configVersions, params.version);
  const requested = typeof params.framework === "string" ? [params.framework] : params.framework ?? [];
  const selected = review ? frameworks.filter((option) => requested.includes(option)) : frameworks.slice(0, 1);
  const dataset = selectOption(datasets, params.dataset);
  const profile = selectOption(profiles, params.profile);
  const error = review && selected.length === 0;
  const summary = [
    ["Target", target],
    ["Agent Config", version],
    ["Frameworks", selected.join(" / ")],
    ["Dataset Version", dataset],
    ["Profile", profile],
  ];

  return <div className="shell">
    <Sidebar section="safety" />
    <main className="observation-list safety-page">
      <header>
        <div className="heading"><span className="home"><Shield size={24} /></span><div>
          <h1>New Safety Run</h1><p>Configure and preview a safety evaluation run.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <nav aria-label="Safety Evaluation"><Link href="/safety">← Back to Safety Overview</Link></nav>
        <div className="safety-new-grid">
          <section className="card panel">
            <h2>Run Configuration</h2>
            <form action="/safety/new" className="observation-filters safety-new-form">
              <input type="hidden" name="review" value="1" />
              <label>Target<select name="target" defaultValue={target}>{targets.map((option) => <option key={option}>{option}</option>)}<option disabled>Full Agent (Voice — coming soon)</option></select></label>
              <label>Agent Config<select name="version" defaultValue={version}>{configVersions.map((option) => <option key={option}>{option}</option>)}</select></label>
              <fieldset aria-describedby={error ? "framework-error" : undefined}><legend>Frameworks</legend>
                {frameworks.map((option) => <label key={option}><input type="checkbox" name="framework" value={option} defaultChecked={selected.includes(option)} />{option}</label>)}
                {error && <p id="framework-error" role="alert">Select at least one framework.</p>}
              </fieldset>
              <label>Dataset Version<select name="dataset" defaultValue={dataset}>{datasets.map((option) => <option key={option}>{option}</option>)}</select></label>
              <label>Profile<select name="profile" defaultValue={profile}>{profiles.map((option) => <option key={option}>{option}</option>)}</select></label>
              <div className="observation-filter-actions"><button type="submit"><ClipboardCheck size={16} /> Preview Run</button></div>
            </form>
          </section>
          <section className="card panel">
            <h2>Configuration Preview</h2>
            {review && !error ? <dl className="safety-review">
              {summary.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
            </dl> : <p className="safety-caption">Click &ldquo;Preview Run&rdquo; to inspect the selected configuration.</p>}
            <dl className="safety-review">
              <div><dt>Isolated Sandbox</dt><dd>Disconnected</dd></div>
              <div><dt>Estimated Budget (USD)</dt><dd>N/A</dd></div>
            </dl>
            <p className="safety-caption">Preview only. Live run execution is not connected yet.</p>
          </section>
        </div>
      </div>
    </main>
  </div>;
}
