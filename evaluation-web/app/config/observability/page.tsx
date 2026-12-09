import Link from "next/link";
import { Activity, ClipboardCheck, LockKeyhole } from "lucide-react";
import Sidebar from "../../sidebar";
import { checkLangfuseConnection } from "../../dashboard-data";
import "../../observation-list.css";
import "../evaluator/evaluator.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Observability Settings | Voice Agent Lab" };

const settings = [
  { key: "sampling", label: "Trace Sampling Rate", options: ["100%", "50%", "25%"], baseline: "100%" },
  { key: "level", label: "Log Level", options: ["INFO", "WARN", "ERROR"], baseline: "INFO" },
  { key: "retention", label: "Redacted Log Retention", options: ["7 days", "14 days", "30 days"], baseline: "14 days" },
];

const fixed = [
  ["Critical Safety Events", "Always recorded"],
  ["Secrets & PII", "Never exported"],
  ["Telemetry Redaction", "Required"],
  ["Audio Recording Storage", "Disabled (sample)"],
] as const;

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function ObservabilityPage({ searchParams }: { searchParams: SearchParams }) {
  const [params, connection] = await Promise.all([searchParams, checkLangfuseConnection()]);
  const status = { connected: "Connected", not_configured: "Not configured or invalid", unauthorized: "Unauthorized — check API keys", unavailable: "Connection check failed" }[connection.state];
  const checkedAt = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Tokyo", dateStyle: "short", timeStyle: "medium" }).format(new Date(connection.checkedAt));
  const preview = params.preview === "1";
  const fields = settings.map((setting) => ({
    ...setting,
    selected: setting.options.find((option) => option === params[setting.key]),
  }));
  const invalid = preview && fields.some(({ selected }) => selected === undefined);
  const changes = fields.filter(({ baseline, selected }) => selected !== undefined && baseline !== selected);

  return <div className="shell">
    <Sidebar section="observability-config" />
    <main className="observation-list">
      <header>
        <div className="heading"><span className="home"><Activity size={24} /></span><div>
          <h1>Observability Settings</h1><p>Manage trace sampling, log level, retention, and Langfuse connectivity.</p>
        </div></div>
        <div className="environment">Environment <strong>Development</strong><span>Preview</span></div>
      </header>
      <div className="content">
        <div className="evaluator-grid">
          <div className="evaluator-stack">
            <section className="card panel">
              <div className="panel-heading"><h2>Traces &amp; Logs</h2><Link href="/traces">Traces →</Link></div>
              <form key={JSON.stringify([preview, fields.map(({ selected }) => selected)])} action="/config/observability" className="evaluator-stack">
                <input type="hidden" name="preview" value="1" />
                <div className="observation-filters">
                  {fields.map(({ key, label, options, baseline, selected }) => <label key={key}>{label}
                    <select name={key} defaultValue={selected ?? baseline}>{options.map((option) => <option key={option}>{option}</option>)}</select>
                  </label>)}
                </div>
                <div className="observation-filter-actions"><button type="submit"><ClipboardCheck size={16} /> Preview Changes</button><Link href="/config/observability">Reset</Link></div>
              </form>
            </section>
            <section className="card panel">
              <h2>Recording &amp; Privacy Policies</h2>
              <dl className="evaluator-summary">{fixed.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
              <p className="evaluator-caption"><LockKeyhole size={16} /> Critical safety events are always recorded regardless of sampling rate.</p>
            </section>
          </div>
          <div className="evaluator-stack">
            <section className="card panel">
              <h2>Change Preview</h2>
              {invalid ? <p role="alert">Verify your selections and submit again.</p> : !preview ? <p>Click &ldquo;Preview Changes&rdquo; to inspect differences from baseline.</p> : changes.length === 0 ? <p>No changes detected.</p> :
                <dl className="evaluator-summary">{changes.map(({ key, label, baseline, selected }) => <div key={key}><dt>{label}</dt><dd>{baseline} → {selected}</dd></div>)}</dl>}
              <p className="evaluator-caption">Preview only. Live persistence is not connected yet.</p>
            </section>
            <section className="card panel">
              <h2>Connection Status</h2>
              <dl className="evaluator-summary"><div><dt>Langfuse</dt><dd>{status}</dd></div><div><dt>Checked At (JST)</dt><dd>{checkedAt}</dd></div></dl>
              <p className="evaluator-caption">Checks Langfuse read API availability directly.</p>
              <div className="observation-filter-actions"><Link href="/config/observability">Recheck Connection</Link></div>
            </section>
          </div>
        </div>
      </div>
    </main>
  </div>;
}
