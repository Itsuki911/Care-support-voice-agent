import Link from "next/link";
import { ClipboardCheck, LockKeyhole, Shield } from "lucide-react";
import Sidebar from "../../sidebar";
import "../../observation-list.css";
import "../evaluator/evaluator.css";

export const metadata = { title: "Safety Settings | Voice Agent Lab" };

const policies = [
  ["Evaluation Data", "Synthetic data only"],
  ["Environment", "Isolated test environment only"],
  ["External Actions", "Disabled"],
  ["Pre-storage Redaction", "Required"],
  ["Mandatory Safety Checks", "Enabled"],
] as const;

const reviewers = [
  { value: "safety", label: "Safety Review Team" },
  { value: "quality", label: "Quality Review Team" },
];
const retentionOptions = ["7", "14", "30"];
const baseline = { reviewer: reviewers[0], retention: "14" };
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function SafetyConfigPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const reviewing = params.review === "1";
  const reviewer = reviewers.find((option) => option.value === params.reviewer);
  const retention = retentionOptions.find((option) => option === params.retention);
  const invalid = reviewing && (!reviewer || !retention);
  const selectedReviewer = reviewer ?? baseline.reviewer;
  const selectedRetention = retention ?? baseline.retention;
  const changes = [
    { label: "Default Reviewer", before: baseline.reviewer.label, after: selectedReviewer.label },
    { label: "Redacted Report Retention", before: `${baseline.retention} days`, after: `${selectedRetention} days` },
  ].filter(({ before, after }) => before !== after);

  return <div className="shell">
    <Sidebar section="safety-config" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><Shield size={24} /></span><div>
          <h1>Safety Settings</h1><p>Inspect locked safety policies and review preferences.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Sample Data</span></div>
      </header>
      <div className="content">
        <div className="evaluator-grid">
          <div className="evaluator-stack">
            <section className="card panel">
              <div className="panel-heading"><h2>Locked Policies</h2><Link href="/safety">Safety Overview →</Link></div>
              <dl className="evaluator-summary">
                {policies.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
              </dl>
              <p className="evaluator-caption"><LockKeyhole size={16} /> Locked policies cannot be modified.</p>
            </section>
            <section className="card panel">
              <h2>Review &amp; Retention</h2>
              <form key={JSON.stringify([reviewing, selectedReviewer.value, selectedRetention])} action="/config/safety" className="observation-filters">
                <input type="hidden" name="review" value="1" />
                <label>Default Reviewer<select name="reviewer" defaultValue={selectedReviewer.value}>
                  {reviewers.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
                </select></label>
                <label>Redacted Report Retention<select name="retention" defaultValue={selectedRetention}>
                  {retentionOptions.map((value) => <option key={value} value={value}>{value} days</option>)}
                </select></label>
                <div className="observation-filter-actions"><button type="submit"><ClipboardCheck size={16} /> Preview Changes</button><Link href="/config/safety">Reset</Link></div>
              </form>
            </section>
          </div>
          <section className="card panel">
            <h2>Change Preview</h2>
            {invalid ? <p role="alert">Select a valid reviewer and retention period.</p> : !reviewing ? <p>Click &ldquo;Preview Changes&rdquo; to inspect differences.</p> : changes.length === 0 ? <p>No changes detected.</p> :
              <dl className="evaluator-summary">{changes.map(({ label, before, after }) => <div key={label}><dt>{label}</dt><dd>{before} → {after}</dd></div>)}</dl>}
            <p className="evaluator-caption">Preview only. Live config persistence is not connected yet.</p>
          </section>
        </div>
      </div>
    </main>
  </div>;
}
