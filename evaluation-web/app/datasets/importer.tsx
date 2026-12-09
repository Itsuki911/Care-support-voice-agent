"use client";

import { useState } from "react";
import { FileSearch, Upload } from "lucide-react";
import { errorText, studio, versionPath, type Turn, type Validation } from "./studio-api";

type Inspection = {
  columns: string[];
  mapping: Record<string, string>;
  count: number;
  preview: Record<string, string>[];
};
export type ImportResult = { revision: number; rows: Turn[]; validation: Validation };

export default function Importer({
  id,
  revision,
  disabled,
  onImport,
}: {
  id: string;
  revision: number;
  disabled: boolean;
  onImport: (result: ImportResult) => void;
}) {
  const [dataset, setDataset] = useState<File>();
  const [audio, setAudio] = useState<File[]>([]);
  const [inspection, setInspection] = useState<Inspection>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function inspect() {
    if (!dataset) return;
    setBusy(true);
    setError("");
    const body = new FormData();
    body.append("dataset", dataset);
    try {
      setInspection(await studio<Inspection>("import/inspect", body));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!dataset || !inspection) return;
    setBusy(true);
    setError("");
    const body = new FormData();
    body.append("dataset", dataset);
    body.append("mapping", JSON.stringify(inspection.mapping));
    body.append("revision", String(revision));
    for (const file of audio) body.append("audio", file);
    try {
      onImport(await studio<ImportResult>(`${versionPath(id)}/import`, body));
      setDataset(undefined);
      setInspection(undefined);
      setAudio([]);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card panel">
      <h2>Import Dataset</h2>
      <p className="detail" style={{ marginBottom: 12 }}>
        Supports JSON, JSONL, CSV, and Parquet. Match uploaded audio filenames to audio reference columns.
      </p>
      <fieldset disabled={disabled || busy}>
        <div className="studio-fields">
          <label>
            Dataset File (.json, .jsonl, .csv, .parquet)
            <input
              type="file"
              accept=".json,.jsonl,.csv,.parquet"
              onChange={(e) => {
                setDataset(e.target.files?.[0]);
                setInspection(undefined);
              }}
            />
          </label>
          <label>
            Referenced Audio Files (optional)
            <input
              type="file"
              multiple
              accept="audio/*,.webm,.mp4"
              onChange={(e) => setAudio(Array.from(e.target.files ?? []))}
            />
          </label>
        </div>
        <div className="studio-actions">
          <button type="button" className="studio-btn accent-outline" disabled={!dataset} onClick={inspect}>
            <FileSearch size={14} /> Inspect Columns
          </button>
        </div>

        {inspection && (
          <>
            <h3>Column Mapping</h3>
            <div className="studio-fields">
              {Object.entries(inspection.mapping).map(([field, column]) => (
                <label key={field}>
                  {field}
                  <select
                    value={column}
                    onChange={(e) => {
                      setInspection({
                        ...inspection,
                        mapping: { ...inspection.mapping, [field]: e.target.value },
                      });
                    }}
                  >
                    <option value="">Unmapped</option>
                    {inspection.columns.map((option) => (
                      <option key={option}>{option}</option>
                    ))}
                  </select>
                </label>
              ))}
            </div>

            <h3>Preview ({inspection.count} Turns)</h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {Object.keys(inspection.mapping)
                      .filter((field) => inspection.mapping[field])
                      .map((field) => (
                        <th key={field} scope="col">
                          {field}
                        </th>
                      ))}
                  </tr>
                </thead>
                <tbody>
                  {inspection.preview.map((row, index) => (
                    <tr key={index}>
                      {Object.values(inspection.mapping)
                        .filter(Boolean)
                        .map((column, cell) => (
                          <td key={cell}>{row[column]}</td>
                        ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="studio-actions">
              <button type="button" className="studio-btn primary" onClick={apply}>
                <Upload size={14} /> Replace Draft &amp; Validate
              </button>
            </div>
          </>
        )}
      </fieldset>
      {error && (
        <div role="alert" className="studio-banner error" style={{ marginTop: 12 }}>
          {error}
        </div>
      )}
    </section>
  );
}
