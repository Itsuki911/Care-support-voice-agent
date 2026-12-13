"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Plus, Upload, X } from "lucide-react";
import Importer from "./importer";
import { errorText, executionLink, studio, versionLink, type Version } from "./studio-api";

function stateBadgeClass(state: string): string {
  const s = state.toLowerCase();
  if (s === "published") return "studio-badge published";
  if (s === "draft") return "studio-badge draft";
  return "studio-badge";
}

function validationDotClass(status: string): string {
  const s = status.toUpperCase();
  if (s === "PASS") return "status-dot ok";
  if (s === "FAIL") return "status-dot err";
  if (s === "WARNING") return "status-dot warn";
  return "status-dot";
}

export default function DatasetsView() {
  const [versions, setVersions] = useState<Version[]>();
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const [validationFilter, setValidationFilter] = useState("");
  const [mode, setMode] = useState<"builder" | "import">();
  const [newCategory, setNewCategory] = useState("Voice");
  const [purpose, setPurpose] = useState("dialogue");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    studio<Version[]>("versions")
      .then(setVersions)
      .catch((err) => setError(errorText(err)));
  }, []);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError("");
    setBusy(true);
    try {
      const { id } = await studio<{ id: string }>("datasets", {
        name: form.get("name"),
        description: form.get("description"),
        category: newCategory,
        purpose,
        language: form.get("language"),
        consent: form.get("consent") === "on",
      });
      window.location.assign(versionLink(id) + "?builder=1");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  const hasFilters = Boolean(query.trim() || category || status || validationFilter);

  const rows = versions?.filter((row) => {
    if (category && row.category !== category) return false;
    if (status && row.state !== status) return false;
    if (validationFilter && row.summary.status.toUpperCase() !== validationFilter) return false;
    const term = query.trim().toLowerCase();
    if (term && ![row.name, row.id, row.dataset_id].some((v) => v.toLowerCase().includes(term))) {
      return false;
    }
    return true;
  });

  function clearFilters() {
    setQuery("");
    setCategory("");
    setStatus("");
    setValidationFilter("");
  }

  return (
    <div className="content">
      <section className="filter-toolbar" aria-label="Dataset actions and filters">
        <div className="studio-filter-row">
          <input
            type="search"
            aria-label="Search datasets by name or ID"
            placeholder="Search by dataset name or ID..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <select
            aria-label="Category filter"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">Category: All</option>
            <option value="Voice">Voice</option>
            <option value="Text">Text</option>
          </select>
          <select
            aria-label="Status filter"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="">Status: All</option>
            <option value="Draft">Draft</option>
            <option value="Published">Published</option>
            <option value="Archived">Archived</option>
          </select>
          <select
            aria-label="Validation filter"
            value={validationFilter}
            onChange={(e) => setValidationFilter(e.target.value)}
          >
            <option value="">Validation: All</option>
            <option value="PASS">PASS</option>
            <option value="WARNING">WARNING</option>
            <option value="FAIL">FAIL</option>
          </select>
          {hasFilters && (
            <button type="button" className="studio-btn" onClick={clearFilters}>
              <X size={14} /> Clear
            </button>
          )}
          <button
            type="button"
            className="studio-btn primary"
            onClick={() => setMode(mode === "builder" ? undefined : "builder")}
          >
            <Plus size={14} /> Create Dataset
          </button>
          <button
            type="button"
            className="studio-btn accent-outline"
            onClick={() => setMode(mode === "import" ? undefined : "import")}
          >
            <Upload size={14} /> Import Dataset
          </button>
        </div>
      </section>

      {error && (
        <div role="alert" className="studio-banner error">
          {error}
        </div>
      )}

      {mode === "builder" && (
        <form className="card panel" onSubmit={create}>
          <div className="panel-heading">
            <h2>Create Dataset (Builder)</h2>
            <button
              type="button"
              className="studio-btn sm"
              disabled={busy}
              onClick={() => setMode(undefined)}
            >
              Close
            </button>
          </div>
          <div className="studio-fields">
            <label>
              Dataset Name
              <input name="name" maxLength={120} placeholder="e.g. care-support-voice-v1" required />
            </label>
            <label>
              Category
              <select
                aria-label="Category"
                value={newCategory}
                onChange={(e) => {
                  setNewCategory(e.target.value);
                  if (e.target.value === "Text" && purpose === "stt") setPurpose("dialogue");
                }}
              >
                <option value="Voice">Voice</option>
                <option value="Text">Text</option>
              </select>
            </label>
            <label>
              Evaluation Purpose
              <select value={purpose} onChange={(e) => setPurpose(e.target.value)}>
                <option value="dialogue">Multi-turn Dialogue</option>
                <option value="response">Single Response</option>
                <option value="task">Task / Tool Execution</option>
                {newCategory === "Voice" && <option value="stt">Speech Recognition (STT)</option>}
              </select>
            </label>
            <label>
              Language
              <input name="language" defaultValue="ja" maxLength={40} required />
            </label>
            <label style={{ gridColumn: "1 / -1" }}>
              Description
              <textarea name="description" maxLength={3000} placeholder="Evaluation scope, scenarios, or recording notes..." />
            </label>
          </div>
          <label className="studio-check">
            <input type="checkbox" name="consent" required={newCategory === "Voice"} />
            <span>I confirm this dataset uses synthetic data or test audio with explicit storage &amp; evaluation consent.</span>
          </label>
          <div className="studio-actions">
            <button type="submit" className="studio-btn primary" disabled={busy}>
              {busy ? "Creating..." : "Create Draft"}
            </button>
            <button type="button" className="studio-btn" disabled={busy} onClick={() => setMode(undefined)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {mode === "import" && (
        <Importer
          onClose={() => setMode(undefined)}
          onCreated={(versionId) => window.location.assign(versionLink(versionId))}
        />
      )}

      <section className="section-flat">
        <div className="panel-heading">
          <h2>Dataset Versions</h2>
          <span className="detail">{rows ? `${rows.length} items` : "—"}</span>
        </div>
        {!rows && !error && <p className="detail">Loading dataset versions…</p>}
        {rows?.length === 0 && (
          <p className="observation-list-empty">No dataset versions match the current filters.</p>
        )}
        {!!rows?.length && (
          <div className="table-wrap">
            <table className="dataset-table">
              <thead>
                <tr>
                  {[
                    "Dataset",
                    "Version",
                    "Category",
                    "Status",
                    "Cases",
                    "Total Turns",
                    "Completeness",
                    "Validation",
                    "Source",
                    "Eval Runs",
                    "Action",
                  ].map((label) => (
                    <th scope="col" key={label}>
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <Link href={versionLink(row.id)}>{row.name}</Link>
                    </td>
                    <td>v{row.number}</td>
                    <td>{row.category}</td>
                    <td>
                      <span className={stateBadgeClass(row.state)}>{row.state}</span>
                    </td>
                    <td>{row.summary.conversations}</td>
                    <td>{row.summary.turns}</td>
                    <td>
                      {row.summary.complete === null
                        ? "—"
                        : `${row.summary.complete} / ${row.summary.conversations}`}
                    </td>
                    <td>
                      <span className="status-dot-label">
                        <span className={validationDotClass(row.summary.status)} aria-hidden="true" />
                        {row.summary.status}
                      </span>
                    </td>
                    <td>{row.source}</td>
                    <td>{row.run_count ?? 0}</td>
                    <td>
                      {row.state === "Published" ? (
                        <Link href={executionLink(row.id)} className="studio-link-btn sm accent-outline">
                          Run Eval
                        </Link>
                      ) : (
                        <Link href={versionLink(row.id)} className="studio-link-btn sm">
                          Open
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
