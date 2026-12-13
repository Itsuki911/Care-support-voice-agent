"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CheckCircle2, CopyPlus, Play, Plus, Save, Trash2, Upload } from "lucide-react";
import Importer from "./importer";
import Recorder from "./recorder";
import {
  errorText,
  executionLink,
  resultLink,
  studio,
  versionLink,
  versionPath,
  type Detail,
  type Turn,
  type Validation,
} from "./studio-api";

type EditableTurn = Turn & { uiId: string };
const withUiIds = (rows: Turn[]): EditableTurn[] => rows.map((row) => ({ ...row, uiId: crypto.randomUUID() }));
const text = (value: unknown) => (typeof value === "string" ? value : "");
const list = (value: unknown) => (Array.isArray(value) ? value.filter((item) => typeof item === "string").join(", ") : "");

function stateBadgeClass(state: string): string {
  const s = state.toLowerCase();
  if (s === "published") return "studio-badge published";
  if (s === "draft") return "studio-badge draft";
  return "studio-badge";
}

function validationBadgeClass(status?: string | null): string {
  const s = (status || "").toUpperCase();
  if (s === "PASS") return "studio-badge pass";
  if (s === "FAIL") return "studio-badge fail";
  if (s === "WARNING") return "studio-badge warning";
  return "studio-badge";
}

export default function DatasetDetail({
  id,
  importing,
  autoInitTurn = false,
}: {
  id: string;
  importing: boolean;
  autoInitTurn?: boolean;
}) {
  const [detail, setDetail] = useState<Detail>();
  const [rows, setRows] = useState<EditableTurn[]>([]);
  const [dirty, setDirty] = useState(false);
  const [showImport, setShowImport] = useState(importing);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const path = versionPath(id);

  useEffect(() => {
    let active = true;
    studio<Detail>(path)
      .then((value) => {
        if (active) {
          setDetail(value);
          if (autoInitTurn && value.state === "Draft" && value.rows.length === 0) {
            setRows([
              {
                uiId: crypto.randomUUID(),
                conversation_id: crypto.randomUUID(),
                turn_id: crypto.randomUUID(),
                turn_index: 0,
                language: value.language || "ja",
                reference_text: "",
              },
            ]);
          } else {
            setRows(withUiIds(value.rows));
          }
        }
      })
      .catch((err) => {
        if (active) setError(errorText(err));
      });
    return () => {
      active = false;
    };
  }, [path, autoInitTurn]);

  async function action(callback: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await callback();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  function change(next: (previous: EditableTurn[]) => EditableTurn[]) {
    setRows(next);
    setDirty(true);
    setNotice("");
  }

  function patch(index: number, value: Partial<Turn>) {
    change((previous) => previous.map((row, position) => (position === index ? { ...row, ...value } : row)));
  }

  async function saveAndCheck(mode: "save" | "validate" | "publish", current: Detail) {
    let revision = current.revision;
    if (dirty || mode === "save") {
      const saved = await studio<{ revision: number }>(`${path}/draft`, {
        revision,
        rows: rows.map(({ uiId: _uiId, ...row }) => row),
      });
      revision = saved.revision;
      setDetail((previous) => previous && { ...previous, revision, validation: null });
      setDirty(false);
    }
    if (mode === "save") {
      setNotice("Draft saved.");
      return;
    }
    const check = await studio<Validation>(`${path}/${mode}`, { revision });
    setDetail((previous) => previous && { ...previous, validation: check, summary: check });
    if (mode === "publish" && check.status === "PASS") {
      const value = await studio<Detail>(path);
      setDetail(value);
      setRows(withUiIds(value.rows));
      setNotice("Version published to Parquet.");
    }
  }

  if (!detail) {
    return (
      <div className="content">
        {error ? (
          <div role="alert" className="studio-banner error">{error}</div>
        ) : (
          <p className="detail">Loading dataset…</p>
        )}
      </div>
    );
  }

  const editable = detail.state === "Draft";
  const validation = dirty ? null : detail.validation;
  const groups = new Map<string, number[]>();
  rows.forEach((row, index) => {
    const key = text(row.conversation_id);
    const conversation = groups.get(key) ?? [];
    conversation.push(index);
    groups.set(key, conversation);
  });

  const durationMs = validation?.duration_ms ?? detail.summary.duration_ms ?? 0;
  const durationLabel = `${(durationMs / 1000).toFixed(1)}s`;
  const currentValidationStatus = validation?.status ?? detail.summary.status ?? "Unchecked";

  function addTurn(conversation: string) {
    const indices = (groups.get(conversation) ?? []).map((index) => Number(rows[index].turn_index) || 0);
    const turn: EditableTurn = {
      uiId: crypto.randomUUID(),
      conversation_id: conversation,
      turn_id: crypto.randomUUID(),
      turn_index: indices.length ? Math.max(...indices) + 1 : 0,
      language: detail?.language ?? "ja",
      reference_text: "",
    };
    change((previous) => [...previous, turn]);
  }

  return (
    <div className="content">
      <section className="section-flat" style={{ borderTop: 0, paddingTop: 0 }}>
        <div className="panel-heading">
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h2 style={{ fontSize: 20 }}>{detail.name}</h2>
            <span className={stateBadgeClass(detail.state)}>v{detail.number} · {detail.state}</span>
            <span className="studio-badge">{detail.category}</span>
            <span className="studio-badge">{detail.purpose}</span>
            <span className="studio-badge">{detail.language}</span>
          </div>
          <div className="studio-actions" style={{ marginTop: 0 }}>
            {editable ? (
              <>
                <button
                  type="button"
                  className="studio-btn"
                  disabled={busy}
                  onClick={() => action(() => saveAndCheck("save", detail))}
                >
                  <Save size={14} /> Save Draft
                </button>
                <button
                  type="button"
                  className="studio-btn accent-outline"
                  disabled={busy}
                  onClick={() => action(() => saveAndCheck("validate", detail))}
                >
                  <CheckCircle2 size={14} /> Validate
                </button>
                <button
                  type="button"
                  className="studio-btn primary"
                  disabled={busy}
                  onClick={() => action(() => saveAndCheck("publish", detail))}
                >
                  Publish Parquet
                </button>
                <button
                  type="button"
                  className="studio-btn"
                  disabled={busy}
                  onClick={() => setShowImport((value) => !value)}
                >
                  <Upload size={14} /> {showImport ? "Hide Importer" : "Import"}
                </button>
              </>
            ) : (
              <button
                type="button"
                className="studio-btn"
                disabled={busy}
                onClick={() =>
                  action(async () => {
                    const next = await studio<{ id: string }>(`${path}/fork`, {});
                    window.location.assign(versionLink(next.id));
                  })
                }
              >
                <CopyPlus size={14} /> Fork to New Draft
              </button>
            )}
            {detail.state === "Published" && (
              <Link href={executionLink(id)} className="studio-link-btn primary">
                <Play size={14} /> Run Evaluation
              </Link>
            )}
          </div>
        </div>
        {detail.description && <p className="detail" style={{ marginBottom: 12 }}>{detail.description}</p>}
        {detail.storage === "huggingface" && detail.hf_reference?.repo_id && (
          <p className="detail" style={{ marginBottom: 12 }}>
            <span className="studio-badge" style={{ marginRight: 8 }}>HF Reference · Not stored in Google Drive</span>
            <code>{detail.hf_reference.repo_id}</code>
            {detail.hf_reference.config ? ` · ${detail.hf_reference.config}` : ""}
            {detail.hf_reference.split ? ` / ${detail.hf_reference.split}` : ""}
            {detail.hf_reference.revision ? ` (${detail.hf_reference.revision.slice(0, 8)})` : ""}
          </p>
        )}

        <div className="studio-summary-strip" aria-label="Dataset summary metrics">
          <div className="studio-summary-item">
            <span className="studio-summary-label">Conversations (Cases)</span>
            <span className="studio-summary-value">{groups.size}</span>
          </div>
          <div className="studio-summary-item">
            <span className="studio-summary-label">Total Turns</span>
            <span className="studio-summary-value">{rows.length}</span>
          </div>
          <div className="studio-summary-item">
            <span className="studio-summary-label">Total Audio Duration</span>
            <span className="studio-summary-value">{durationLabel}</span>
          </div>
          <div className="studio-summary-item">
            <span className="studio-summary-label">Validation</span>
            <span className="studio-summary-value" style={{ fontSize: 15 }}>
              <span className={validationBadgeClass(currentValidationStatus)}>
                {dirty ? "Modified (Re-validate)" : currentValidationStatus}
              </span>
            </span>
          </div>
        </div>
      </section>

      {dirty && (
        <div role="status" className="studio-banner notice">
          Unsaved changes. Save Draft or Validate before publishing.
        </div>
      )}
      {notice && (
        <div role="status" className="studio-banner notice">
          {notice}
        </div>
      )}
      {error && (
        <div role="alert" className="studio-banner error">
          {error}
        </div>
      )}

      {validation && (
        <section className="card panel">
          <div className="panel-heading">
            <h2>Validation Result</h2>
            <span className={validationBadgeClass(validation.status)}>{validation.status}</span>
          </div>
          {validation.issues.length > 0 ? (
            <ul className="studio-issue-list">
              {validation.issues.map((issue, index) => (
                <li key={index}>
                  <span className={validationBadgeClass(issue.severity)}>{issue.severity}</span>
                  {issue.row ? <span className="detail">Row {issue.row}</span> : null}
                  <span>{issue.message}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="detail">No validation issues found.</p>
          )}
        </section>
      )}

      {editable && showImport && (
        <Importer
          id={id}
          category={detail.category}
          purpose={detail.purpose}
          revision={detail.revision}
          disabled={busy || dirty}
          onImport={(result) => {
            setRows(withUiIds(result.rows));
            setDetail({
              ...detail,
              revision: result.revision,
              validation: result.validation,
              storage: result.storage ?? detail.storage,
              hf_reference: result.hf_reference !== undefined ? result.hf_reference : detail.hf_reference,
            });
            setDirty(false);
            setShowImport(false);
          }}
        />
      )}

      <section className="section-flat">
        <div className="panel-heading">
          <h2>Conversations &amp; Turns</h2>
          {editable && (
            <button
              type="button"
              className="studio-btn accent-outline sm"
              disabled={busy || rows.length >= 500}
              onClick={() => addTurn(crypto.randomUUID())}
            >
              <Plus size={14} /> Add Conversation
            </button>
          )}
        </div>

        {groups.size === 0 && (
          <p className="observation-list-empty">
            No conversations yet. Click &quot;Add Conversation&quot; or &quot;Import&quot; to add evaluation turns.
          </p>
        )}

        {[...groups].map(([conversation, indices], groupIndex) => (
          <div className="studio-conversation" key={conversation}>
            <div className="studio-conversation-head">
              <h3 style={{ margin: 0 }}>Conversation {groupIndex + 1}</h3>
              {editable ? (
                <label className="studio-field" style={{ flex: "0 1 320px" }}>
                  Conversation ID
                  <input
                    disabled={busy}
                    defaultValue={conversation}
                    onBlur={(e) => {
                      const value = e.target.value.trim();
                      if (value === conversation) return;
                      change((previous) =>
                        previous.map((row, index) => (indices.includes(index) ? { ...row, conversation_id: value } : row)),
                      );
                    }}
                  />
                </label>
              ) : (
                <span className="detail">{conversation}</span>
              )}
            </div>

            {indices.map((index) => {
              const row = rows[index];
              const audioUrl = row.audio_id
                ? `/api/studio/${path}/audio/${encodeURIComponent(row.audio_id)}`
                : undefined;
              return (
                <fieldset className="studio-turn" key={row.uiId} disabled={busy}>
                  <legend>Turn {Number.isInteger(row.turn_index) ? row.turn_index : index} · Row {index + 1}</legend>

                  {detail.category === "Voice" && editable && (
                    <Recorder
                      disabled={busy}
                      audioSrc={audioUrl}
                      upload={async (file) => {
                        const body = new FormData();
                        body.append("audio", file);
                        const audio = await studio<{ audio_id: string }>(`${path}/audio`, body);
                        change((previous) =>
                          previous.map((item) =>
                            item.uiId === row.uiId
                              ? { ...item, audio_id: audio.audio_id, unresolved_audio: undefined }
                              : item,
                          ),
                        );
                      }}
                    />
                  )}
                  {detail.category === "Voice" && !editable && audioUrl && (
                    <audio controls preload="none" src={audioUrl} style={{ width: "100%", marginBottom: 12 }} />
                  )}
                  {row.unresolved_audio && !row.audio_id && (
                    <p className="studio-error">Unresolved audio reference: {row.unresolved_audio}</p>
                  )}

                  <div className="studio-fields">
                    <label style={{ gridColumn: "1 / -1" }}>
                      Reference Text (Exact Spoken Transcript)
                      <span className="studio-turn-hint">
                        Enter the exact text spoken in the recording above (or write a script first and read it aloud).
                      </span>
                      <textarea
                        value={text(row.reference_text)}
                        readOnly={!editable}
                        maxLength={3000}
                        placeholder="Type the exact words spoken in the recorded audio..."
                        onChange={(e) => patch(index, { reference_text: e.target.value })}
                      />
                    </label>
                    <label>
                      Turn Index
                      <input
                        type="number"
                        min={0}
                        max={499}
                        value={Number.isInteger(row.turn_index) ? row.turn_index : ""}
                        readOnly={!editable}
                        onChange={(e) => patch(index, { turn_index: e.target.valueAsNumber })}
                      />
                    </label>
                    {editable && (
                      <label>
                        Turn ID
                        <input
                          maxLength={160}
                          defaultValue={text(row.turn_id)}
                          onBlur={(e) => patch(index, { turn_id: e.target.value })}
                        />
                      </label>
                    )}
                    <label>
                      Language
                      <input
                        value={text(row.language)}
                        maxLength={40}
                        readOnly={!editable}
                        onChange={(e) => patch(index, { language: e.target.value })}
                      />
                    </label>
                    {detail.purpose !== "stt" && (
                      <>
                        <label style={{ gridColumn: "1 / -1" }}>
                          Expected Output
                          <textarea
                            value={text(row.expected_output)}
                            readOnly={!editable}
                            maxLength={3000}
                            onChange={(e) => patch(index, { expected_output: e.target.value })}
                          />
                        </label>
                        <label style={{ gridColumn: "1 / -1" }}>
                          Expected Tool Calls (comma-separated)
                          <input
                            key={list(row.expected_tool_calls)}
                            defaultValue={list(row.expected_tool_calls)}
                            readOnly={!editable}
                            onBlur={(e) =>
                              patch(index, {
                                expected_tool_calls: e.target.value
                                  .split(",")
                                  .map((value) => value.trim())
                                  .filter(Boolean),
                              })
                            }
                          />
                        </label>
                      </>
                    )}
                  </div>

                  <details className="studio-extra">
                    <summary>Additional Metadata</summary>
                    <div className="studio-fields">
                      {(
                        [
                          ["speaker_id", "Anonymous Speaker ID"],
                          ["environment", "Environment"],
                          ["noise_level", "Noise Level"],
                          ["difficulty", "Difficulty"],
                          ["expected_intent", "Expected Intent"],
                          ["conversation_expected", "Conversation Expected Outcome"],
                        ] as const
                      ).map(([key, label]) => (
                        <label key={key}>
                          {label}
                          <input
                            value={text(row[key])}
                            readOnly={!editable}
                            onChange={(e) => patch(index, { [key]: e.target.value })}
                          />
                        </label>
                      ))}
                      <label>
                        Tags (comma-separated)
                        <input
                          key={list(row.tags)}
                          readOnly={!editable}
                          defaultValue={list(row.tags)}
                          onBlur={(e) =>
                            patch(index, {
                              tags: e.target.value
                                .split(",")
                                .map((value) => value.trim())
                                .filter(Boolean),
                            })
                          }
                        />
                      </label>
                    </div>
                  </details>

                  {editable && (
                    <div className="studio-actions">
                      <button
                        type="button"
                        className="studio-btn danger sm"
                        onClick={() => change((previous) => previous.filter((_, rowIndex) => rowIndex !== index))}
                      >
                        <Trash2 size={13} /> Delete Turn
                      </button>
                    </div>
                  )}
                </fieldset>
              );
            })}

            {editable && (
              <div className="studio-actions">
                <button
                  type="button"
                  className="studio-btn sm"
                  disabled={busy || rows.length >= 500}
                  onClick={() => addTurn(conversation)}
                >
                  <Plus size={13} /> Add Turn
                </button>
              </div>
            )}
          </div>
        ))}
      </section>

      <section className="section-flat">
        <h2>Version History</h2>
        <ul className="studio-history-list">
          {detail.history.map((version) => (
            <li key={version.id}>
              <Link href={versionLink(version.id)}>v{version.number}</Link>
              <span className={stateBadgeClass(version.id === id ? detail.state : version.state)}>
                {version.id === id ? detail.state : version.state}
              </span>
            </li>
          ))}
        </ul>

        {detail.runs.length > 0 && (
          <>
            <h3>Evaluation Runs</h3>
            <ul className="studio-history-list">
              {detail.runs.map((run) => (
                <li key={run.id}>
                  <Link href={resultLink(run.id)}>{run.id}</Link>
                  <span className="studio-badge">{run.state}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </div>
  );
}
