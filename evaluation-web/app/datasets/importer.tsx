"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink, FileSearch, FolderOpen, Globe, Loader2, Search, Sparkles, Upload } from "lucide-react";
import {
  errorText,
  studio,
  versionPath,
  type HfReference,
  type Turn,
  type Validation,
} from "./studio-api";

type Inspection = {
  columns: string[];
  mapping: Record<string, string>;
  count: number;
  preview: Record<string, string>[];
  repo_id?: string;
  revision?: string;
  config?: string;
  split?: string;
  max_rows?: number;
};

type ScannedFile = {
  file: File;
  relPath: string;
};

type HfSearchItem = {
  repo_id: string;
  downloads: number;
  likes: number;
  last_modified: string | null;
  gated: boolean;
  private: boolean;
  languages: string[];
  tasks: string[];
  tags: string[];
};

type HfInfo = {
  repo_id: string;
  revision: string;
  gated: boolean;
  private: boolean;
  downloads: number;
  likes: number;
  configs: Record<string, string[]>;
  default_config: string;
  default_split: string;
};

type FsFileHandle = { kind: "file"; name: string; getFile: () => Promise<File> };
type FsDirHandle = {
  kind: "directory";
  name: string;
  values: () => AsyncIterable<FsFileHandle | FsDirHandle>;
};

export type ImportResult = {
  revision: number;
  rows: Turn[];
  validation: Validation;
  storage?: "google_drive" | "huggingface";
  hf_reference?: HfReference | null;
};

const DATA_EXTS = new Set([".json", ".jsonl", ".csv", ".parquet"]);
const AUDIO_EXTS = new Set([".wav", ".mp3", ".flac", ".ogg", ".webm", ".mp4", ".m4a"]);

function extOf(name: string): string {
  const idx = name.lastIndexOf(".");
  return idx >= 0 ? name.slice(idx).toLowerCase() : "";
}

async function scanDirectoryHandle(handle: FsDirHandle, prefix = ""): Promise<ScannedFile[]> {
  const collected: ScannedFile[] = [];
  for await (const entry of handle.values()) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.kind === "file") {
      const ext = extOf(entry.name);
      if (DATA_EXTS.has(ext) || AUDIO_EXTS.has(ext)) {
        collected.push({ file: await entry.getFile(), relPath: rel });
      }
    } else if (entry.kind === "directory" && !entry.name.startsWith(".")) {
      const nested = await scanDirectoryHandle(entry, rel);
      collected.push(...nested);
    }
  }
  return collected;
}

export default function Importer({
  id,
  category = "Voice",
  purpose = "dialogue",
  revision = 0,
  disabled = false,
  onImport,
  onCreated,
  onClose,
}: {
  id?: string;
  category?: "Voice" | "Text";
  purpose?: string;
  revision?: number;
  disabled?: boolean;
  onImport?: (result: ImportResult) => void;
  onCreated?: (versionId: string) => void;
  onClose?: () => void;
}) {
  const isCreateMode = !id;
  const [mode, setMode] = useState<"folder" | "huggingface">("folder");
  const [osPickerLabel, setOsPickerLabel] = useState("Select Dataset Folder");

  // Create-mode dataset metadata (auto-filled from folder or HF repo)
  const [datasetName, setDatasetName] = useState("");
  const [newCategory, setNewCategory] = useState<"Voice" | "Text">(category);
  const [newPurpose, setNewPurpose] = useState(purpose);
  const [newLanguage, setNewLanguage] = useState("ja");
  const [newConsent, setNewConsent] = useState(false);
  const [autoFillNote, setAutoFillNote] = useState("");
  const [createdDraftId, setCreatedDraftId] = useState<string | null>(null);

  // Local folder state
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const [folderName, setFolderName] = useState("");
  const [dataFiles, setDataFiles] = useState<ScannedFile[]>([]);
  const [selectedDataPath, setSelectedDataPath] = useState("");
  const [audioFiles, setAudioFiles] = useState<ScannedFile[]>([]);

  // Hugging Face state (Plan A)
  const [hfQuery, setHfQuery] = useState("");
  const [hfModality, setHfModality] = useState<"all" | "audio" | "text">(category === "Voice" ? "audio" : "all");
  const [hfLanguage, setHfLanguage] = useState<"" | "ja" | "en">("ja");
  const [hfSort, setHfSort] = useState<"downloads" | "likes" | "last_modified">("downloads");
  const [hfPublicOnly, setHfPublicOnly] = useState(true);
  const [hfResults, setHfResults] = useState<HfSearchItem[]>([]);
  const [hfSearched, setHfSearched] = useState(false);
  const [hfInfo, setHfInfo] = useState<HfInfo | null>(null);
  const [hfConfig, setHfConfig] = useState("");
  const [hfSplit, setHfSplit] = useState("train");
  const [hfMaxRows, setHfMaxRows] = useState(50);

  // Shared inspection & status
  const [inspection, setInspection] = useState<Inspection>();
  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState("");
  const [busySeconds, setBusySeconds] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!busy) {
      setBusySeconds(0);
      return;
    }
    const timer = setInterval(() => {
      setBusySeconds((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, [busy]);

  useEffect(() => {
    if (typeof navigator !== "undefined") {
      const ua = navigator.userAgent || "";
      if (/Mac/i.test(ua)) setOsPickerLabel("Open Folder in Finder");
      else if (/Windows/i.test(ua)) setOsPickerLabel("Open Folder in Explorer");
    }
  }, []);

  const selectedDataFile = dataFiles.find((item) => item.relPath === selectedDataPath)?.file;

  function applyScannedFiles(rootName: string, items: ScannedFile[]) {
    const datasets = items.filter((item) => DATA_EXTS.has(extOf(item.relPath)));
    const audios = items.filter((item) => AUDIO_EXTS.has(extOf(item.relPath)));
    setFolderName(rootName);
    setDataFiles(datasets);
    setAudioFiles(audios);
    setSelectedDataPath(datasets[0]?.relPath ?? "");
    setInspection(undefined);
    if (isCreateMode) {
      setDatasetName(rootName.slice(0, 120));
      setNewCategory(audios.length > 0 ? "Voice" : "Text");
    }
    if (datasets.length === 0) {
      setError("No supported dataset file (.json, .jsonl, .csv, .parquet) was found in the selected folder.");
    } else {
      setError("");
    }
  }

  async function pickFolder() {
    setError("");
    const win = window as unknown as { showDirectoryPicker?: () => Promise<FsDirHandle> };
    if (typeof win.showDirectoryPicker === "function") {
      try {
        const handle = await win.showDirectoryPicker();
        setBusy(true);
        setBusyLabel("Scanning local folder for dataset and audio files...");
        const scanned = await scanDirectoryHandle(handle);
        applyScannedFiles(handle.name, scanned);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(errorText(err));
      } finally {
        setBusy(false);
        setBusyLabel("");
      }
      return;
    }
    folderInputRef.current?.click();
  }

  function onFallbackFolderSelected(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    const firstRel = (files[0] as File & { webkitRelativePath?: string }).webkitRelativePath || files[0].name;
    const root = firstRel.includes("/") ? firstRel.split("/")[0] : "Selected Folder";
    const scanned: ScannedFile[] = [];
    for (const file of files) {
      const fullRel = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
      const rel = fullRel.startsWith(`${root}/`) ? fullRel.slice(root.length + 1) : fullRel;
      const ext = extOf(rel);
      if (DATA_EXTS.has(ext) || AUDIO_EXTS.has(ext)) {
        scanned.push({ file, relPath: rel });
      }
    }
    applyScannedFiles(root, scanned);
  }

  async function inspectLocal() {
    if (!selectedDataFile) return;
    setBusy(true);
    setBusyLabel(`Inspecting columns in ${selectedDataPath}...`);
    setError("");
    const body = new FormData();
    body.append("dataset", selectedDataFile);
    try {
      setInspection(await studio<Inspection>("import/inspect", body));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      setBusyLabel("");
    }
  }

  async function searchHf() {
    setBusy(true);
    setBusyLabel("Searching Hugging Face Hub...");
    setError("");
    setInspection(undefined);
    const trimmed = hfQuery.trim();
    // If user pasted a direct repo URL or owner/repo, allow loading info directly too.
    if (trimmed.startsWith("https://huggingface.co/datasets/")) {
      await selectHfRepo(trimmed);
      return;
    }
    try {
      const params = new URLSearchParams({
        q: trimmed,
        modality: hfModality,
        language: hfLanguage,
        sort: hfSort,
        public_only: String(hfPublicOnly),
        limit: "20",
      });
      const res = await studio<{ items: HfSearchItem[] }>(`import/huggingface/search?${params.toString()}`);
      setHfResults(res.items);
      setHfSearched(true);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      setBusyLabel("");
    }
  }

  async function selectHfRepo(repoId: string) {
    setBusy(true);
    setBusyLabel(`Loading configs and splits for ${repoId}...`);
    setError("");
    setInspection(undefined);
    try {
      const params = new URLSearchParams({ repo_id: repoId });
      const info = await studio<HfInfo>(`import/huggingface/info?${params.toString()}`);
      setHfInfo(info);
      setHfConfig(info.default_config);
      setHfSplit(info.default_split);
      if (isCreateMode) {
        setDatasetName(info.repo_id.replace("/", "-").slice(0, 120));
        if (hfModality === "audio") setNewCategory("Voice");
        else if (hfModality === "text") setNewCategory("Text");
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      setBusyLabel("");
    }
  }

  async function inspectHf() {
    if (!hfInfo) return;
    setBusy(true);
    setBusyLabel(`Fetching sample rows from ${hfInfo.repo_id} (${hfSplit}) and inspecting columns...`);
    setError("");
    try {
      const result = await studio<Inspection>("import/huggingface/inspect", {
        repo_id: hfInfo.repo_id,
        config: hfConfig || null,
        split: hfSplit || "train",
        max_rows: Math.max(1, Math.min(500, hfMaxRows || 50)),
      });
      setInspection(result);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      setBusyLabel("");
    }
  }

  function autoFillSettings() {
    if (!inspection) return;
    const mapping = inspection.mapping;
    const preview = inspection.preview || [];
    const reasons: string[] = [];

    // 1. Category (Voice vs Text)
    const audioCol = mapping.audio;
    const hasAudioInPreview = Boolean(
      audioCol &&
        preview.some((row) => {
          const val = row[audioCol] || "";
          return (
            val.includes("音声バイナリ") ||
            /\.(wav|mp3|flac|ogg|webm|mp4|m4a)$/i.test(val.trim())
          );
        }),
    );
    const detectedCategory: "Voice" | "Text" =
      audioCol || hasAudioInPreview || (mode === "folder" && audioFiles.length > 0) ? "Voice" : "Text";
    reasons.push(detectedCategory === "Voice" ? "audio column detected" : "no audio column");

    // 2. Evaluation Purpose
    const hasTools = Boolean(
      mapping.expected_tool_calls && preview.some((row) => Boolean((row[mapping.expected_tool_calls] || "").trim())),
    );
    const hasExpectedOutput = Boolean(
      mapping.expected_output && preview.some((row) => Boolean((row[mapping.expected_output] || "").trim())),
    );
    const hasMultiTurn = Boolean(
      mapping.turn_index && preview.some((row) => Number(row[mapping.turn_index]) > 0),
    );
    let detectedPurpose = "dialogue";
    if (hasTools) {
      detectedPurpose = "task";
      reasons.push("tool calls column present");
    } else if (hasExpectedOutput && !hasMultiTurn) {
      detectedPurpose = "response";
      reasons.push("expected output present");
    } else if (detectedCategory === "Voice" && !hasExpectedOutput && !hasMultiTurn) {
      detectedPurpose = "stt";
      reasons.push("audio + transcript only -> STT");
    } else {
      detectedPurpose = "dialogue";
    }

    // 3. Language
    let detectedLang = "";
    const langCol = mapping.language;
    if (langCol) {
      const firstLang = preview.map((r) => (r[langCol] || "").trim()).find(Boolean);
      if (firstLang && firstLang.length <= 20) detectedLang = firstLang;
    }
    if (!detectedLang) {
      const textCol = mapping.reference_text || inspection.columns[0];
      const sampleText = preview.map((r) => (textCol ? r[textCol] || "" : "")).join(" ");
      if (/[\u3040-\u30ff]/.test(sampleText)) {
        detectedLang = "ja";
        reasons.push("Japanese script detected");
      } else if (/[\uac00-\ud7af]/.test(sampleText)) {
        detectedLang = "ko";
      } else if (/[\u4e00-\u9fff]/.test(sampleText)) {
        detectedLang = "zh";
      } else if (/[A-Za-z]{3,}/.test(sampleText)) {
        detectedLang = "en";
        reasons.push("English text detected");
      } else {
        detectedLang = newLanguage || "ja";
      }
    }

    // 4. Dataset Name
    let detectedName = datasetName.trim();
    if (!detectedName) {
      if (mode === "huggingface" && hfInfo) {
        const base = hfInfo.repo_id.replace("/", "-");
        const suffix = hfSplit && hfSplit !== "train" ? `-${hfSplit}` : "";
        detectedName = `${base}${suffix}`.slice(0, 120);
      } else if (folderName) {
        detectedName = folderName.slice(0, 120);
      } else if (selectedDataPath) {
        detectedName = selectedDataPath.replace(/\.[^.]+$/, "").replace(/[\\/]/g, "-").slice(0, 120);
      } else {
        detectedName = `imported-${detectedCategory.toLowerCase()}-dataset`;
      }
    }

    setDatasetName(detectedName);
    setNewCategory(detectedCategory);
    setNewPurpose(detectedPurpose);
    setNewLanguage(detectedLang);
    setAutoFillNote(
      `Auto-filled: ${detectedCategory} · ${detectedPurpose} · ${detectedLang} (${reasons.join(", ")})`,
    );
  }

  async function applyImport() {
    if (!inspection) return;
    if (isCreateMode) {
      if (!datasetName.trim()) {
        setError("Please enter a Dataset Name.");
        return;
      }
      if (newCategory === "Voice" && !newConsent) {
        setError("Please confirm storage & evaluation consent for Voice datasets.");
        return;
      }
    }
    setBusy(true);
    setBusyLabel(isCreateMode ? `Creating draft and importing ${inspection.count} rows...` : `Importing ${inspection.count} rows and validating...`);
    setError("");
    try {
      let targetId = id || createdDraftId;
      let targetRevision = id ? revision : 0;
      if (!targetId) {
        const created = await studio<{ id: string }>("datasets", {
          name: datasetName.trim(),
          description: mode === "huggingface" && hfInfo ? `Imported from Hugging Face Hub: ${hfInfo.repo_id}` : "",
          category: newCategory,
          purpose: newCategory === "Text" && newPurpose === "stt" ? "dialogue" : newPurpose,
          language: newLanguage.trim() || "ja",
          consent: newCategory === "Voice" ? newConsent : false,
        });
        targetId = created.id;
        targetRevision = 0;
        setCreatedDraftId(created.id);
      }

      if (mode === "folder") {
        if (!selectedDataFile) return;
        const body = new FormData();
        body.append("dataset", selectedDataFile);
        body.append("mapping", JSON.stringify(inspection.mapping));
        body.append("revision", String(targetRevision));
        const paths: string[] = [];
        for (const item of audioFiles) {
          body.append("audio", item.file, item.file.name);
          paths.push(item.relPath);
        }
        if (paths.length > 0) {
          body.append("audio_paths", JSON.stringify(paths));
        }
        const res = await studio<ImportResult>(`${versionPath(targetId)}/import`, body);
        if (isCreateMode && onCreated) {
          onCreated(targetId);
          return;
        }
        onImport?.(res);
        setFolderName("");
        setDataFiles([]);
        setAudioFiles([]);
        setSelectedDataPath("");
        setInspection(undefined);
      } else {
        if (!hfInfo) return;
        const res = await studio<ImportResult>(`${versionPath(targetId)}/import/huggingface`, {
          repo_id: inspection.repo_id || hfInfo.repo_id,
          config: inspection.config ?? (hfConfig || null),
          split: inspection.split || hfSplit || "train",
          max_rows: inspection.max_rows || Math.max(1, Math.min(500, hfMaxRows || 50)),
          revision: inspection.revision || hfInfo.revision,
          mapping: inspection.mapping,
          version_revision: targetRevision,
        });
        if (isCreateMode && onCreated) {
          onCreated(targetId);
          return;
        }
        onImport?.(res);
        setInspection(undefined);
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      setBusyLabel("");
    }
  }

  const availableSplits = hfInfo?.configs?.[hfConfig] ?? (hfInfo ? Object.values(hfInfo.configs)[0] ?? ["train"] : ["train"]);
  const activeCategory = isCreateMode ? newCategory : category;
  const activePurpose = isCreateMode ? newPurpose : purpose;
  const requiredFields = new Set<string>(["reference_text"]);
  if (activeCategory === "Voice") requiredFields.add("audio");
  if (activePurpose === "response") requiredFields.add("expected_output");
  if (activePurpose === "task") requiredFields.add("expected_tool_calls");

  const missingRequired = inspection
    ? Array.from(requiredFields).filter((field) => !inspection.mapping[field])
    : [];
  const needsConsent = isCreateMode && newCategory === "Voice" && !newConsent;
  const needsName = isCreateMode && !datasetName.trim();
  const canImport = Boolean(inspection) && missingRequired.length === 0 && !needsConsent && !needsName;

  return (
    <section className="card panel">
      <div className="panel-heading">
        <h2>Import Dataset</h2>
        {onClose && (
          <button type="button" className="studio-btn sm" disabled={busy} onClick={onClose}>
            Close
          </button>
        )}
      </div>

      <div className="studio-import-tabs" role="tablist" aria-label="Import source">
        <button
          type="button"
          role="tab"
          aria-selected={mode === "folder"}
          className={`studio-import-tab${mode === "folder" ? " active" : ""}`}
          onClick={() => {
            setMode("folder");
            setInspection(undefined);
            setError("");
          }}
        >
          <FolderOpen size={14} /> Local Folder (Google Drive)
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "huggingface"}
          className={`studio-import-tab${mode === "huggingface" ? " active" : ""}`}
          onClick={() => {
            setMode("huggingface");
            setInspection(undefined);
            setError("");
          }}
        >
          <Globe size={14} /> Hugging Face Hub (Reference Only)
        </button>
      </div>

      <fieldset disabled={disabled || busy}>
        {mode === "folder" && (
          <>
            <p className="detail" style={{ marginBottom: 12 }}>
              Select a local folder containing a dataset file (.json, .jsonl, .csv, .parquet) and any referenced audio
              files. Published datasets are stored in Google Drive.
            </p>
            <input
              ref={folderInputRef}
              type="file"
              multiple
              style={{ display: "none" }}
              {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
              onChange={(e) => onFallbackFolderSelected(e.target.files)}
            />
            <div className="studio-folder-box">
              <div>
                <strong>{folderName ? `Folder: ${folderName}` : "No folder selected"}</strong>
                <p className="detail" style={{ marginTop: 4 }}>
                  {folderName
                    ? `Detected ${dataFiles.length} dataset file(s) and ${audioFiles.length} audio file(s).`
                    : "Choose a folder via your OS file browser to load data and audio together."}
                </p>
              </div>
              <button type="button" className="studio-btn accent-outline" onClick={pickFolder}>
                <FolderOpen size={14} /> {osPickerLabel}
              </button>
            </div>

            {dataFiles.length > 0 && (
              <div className="studio-fields">
                <label>
                  Dataset File in Folder
                  <select
                    value={selectedDataPath}
                    onChange={(e) => {
                      setSelectedDataPath(e.target.value);
                      setInspection(undefined);
                    }}
                  >
                    {dataFiles.map((item) => (
                      <option key={item.relPath} value={item.relPath}>
                        {item.relPath}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}

            <div className="studio-actions">
              <button
                type="button"
                className="studio-btn accent-outline"
                disabled={!selectedDataFile}
                onClick={inspectLocal}
              >
                <FileSearch size={14} /> Inspect Columns
              </button>
            </div>
          </>
        )}

        {mode === "huggingface" && (
          <>
            <p className="detail" style={{ marginBottom: 12 }}>
              Search public datasets on Hugging Face Hub or paste a Repo ID / URL. Imported Hugging Face datasets are
              referenced by commit SHA and are <strong>not</strong> stored in Google Drive.
            </p>

            <div className="studio-hf-search-bar">
              <input
                type="text"
                placeholder="Search Hugging Face datasets (e.g. japanese speech, jvs, or owner/repo)..."
                value={hfQuery}
                onChange={(e) => setHfQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void searchHf();
                  }
                }}
              />
              <button type="button" className="studio-btn primary" onClick={searchHf}>
                <Search size={14} /> Search
              </button>
            </div>

            <div className="studio-hf-filters">
              <select
                aria-label="Modality filter"
                value={hfModality}
                onChange={(e) => setHfModality(e.target.value as "all" | "audio" | "text")}
              >
                <option value="all">Modality: All</option>
                <option value="audio">Modality: Audio</option>
                <option value="text">Modality: Text</option>
              </select>
              <select
                aria-label="Language filter"
                value={hfLanguage}
                onChange={(e) => setHfLanguage(e.target.value as "" | "ja" | "en")}
              >
                <option value="">Language: All</option>
                <option value="ja">Language: Japanese (ja)</option>
                <option value="en">Language: English (en)</option>
              </select>
              <select
                aria-label="Sort order"
                value={hfSort}
                onChange={(e) => setHfSort(e.target.value as "downloads" | "likes" | "last_modified")}
              >
                <option value="downloads">Sort: Downloads</option>
                <option value="likes">Sort: Likes</option>
                <option value="last_modified">Sort: Updated</option>
              </select>
              <label className="studio-check" style={{ margin: 0 }}>
                <input
                  type="checkbox"
                  checked={hfPublicOnly}
                  onChange={(e) => setHfPublicOnly(e.target.checked)}
                />
                <span>Public only</span>
              </label>
              {hfQuery.trim().includes("/") && !hfQuery.trim().includes(" ") && (
                <button
                  type="button"
                  className="studio-btn sm"
                  onClick={() => selectHfRepo(hfQuery.trim())}
                >
                  Load Repo Directly
                </button>
              )}
            </div>

            {hfSearched && (
              hfResults.length > 0 ? (
                <ul className="studio-hf-list" aria-label="Hugging Face search results">
                  {hfResults.map((item) => {
                    const isSelected = hfInfo?.repo_id === item.repo_id;
                    return (
                      <li
                        key={item.repo_id}
                        className={`studio-hf-item${isSelected ? " selected" : ""}`}
                        onClick={() => selectHfRepo(item.repo_id)}
                      >
                        <div>
                          <strong>{item.repo_id}</strong>
                          <div className="studio-hf-meta" style={{ marginTop: 3 }}>
                            <span className={`studio-badge ${item.gated ? "warning" : "pass"}`}>
                              {item.gated ? "Gated" : "Public"}
                            </span>
                            {item.languages.length > 0 && <span>Lang: {item.languages.join(", ")}</span>}
                            {item.tasks.length > 0 && <span>{item.tasks.join(", ")}</span>}
                            <span>↓ {item.downloads.toLocaleString()}</span>
                            <span>♥ {item.likes.toLocaleString()}</span>
                          </div>
                        </div>
                        <a
                          href={`https://huggingface.co/datasets/${item.repo_id}`}
                          target="_blank"
                          rel="noreferrer"
                          className="studio-btn sm"
                          onClick={(e) => e.stopPropagation()}
                          title="Open on Hugging Face"
                        >
                          <ExternalLink size={12} />
                        </a>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="detail" style={{ marginBottom: 12 }}>
                  No datasets matched your query. Try relaxing filters or entering an exact <code>owner/repo</code>.
                </p>
              )
            )}

            {hfInfo && (
              <div className="studio-hf-selected-box">
                <div className="panel-heading" style={{ marginBottom: 10 }}>
                  <strong>{hfInfo.repo_id}</strong>
                  <span className="detail">Commit: <code>{hfInfo.revision.slice(0, 8)}</code></span>
                </div>
                {hfInfo.gated && (
                  <p className="detail" style={{ marginBottom: 10, color: "var(--accent-hover)" }}>
                    This dataset is gated. Ensure your server has <code>HF_TOKEN</code> configured and access granted.
                  </p>
                )}
                <div className="studio-fields">
                  <label>
                    Config (Subset)
                    <select
                      value={hfConfig}
                      onChange={(e) => {
                        const nextCfg = e.target.value;
                        setHfConfig(nextCfg);
                        const splits = hfInfo.configs[nextCfg] || ["train"];
                        setHfSplit(splits[0] || "train");
                        setInspection(undefined);
                      }}
                    >
                      {Object.keys(hfInfo.configs).map((cfg) => (
                        <option key={cfg} value={cfg}>
                          {cfg}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Split
                    <select
                      value={hfSplit}
                      onChange={(e) => {
                        setHfSplit(e.target.value);
                        setInspection(undefined);
                      }}
                    >
                      {availableSplits.map((spl) => (
                        <option key={spl} value={spl}>
                          {spl}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Max Rows (1–500)
                    <input
                      type="number"
                      min={1}
                      max={500}
                      value={hfMaxRows}
                      onChange={(e) => {
                        setHfMaxRows(e.target.valueAsNumber || 50);
                        setInspection(undefined);
                      }}
                    />
                  </label>
                </div>
                <div className="studio-actions">
                  <button type="button" className="studio-btn accent-outline" onClick={inspectHf}>
                    <FileSearch size={14} /> Inspect Columns
                  </button>
                </div>
              </div>
            )}
          </>
        )}

        {inspection && (
          <>
            <h3 style={{ marginTop: 14 }}>Column Mapping</h3>
            {missingRequired.length > 0 ? (
              <div role="alert" className="studio-readiness blocked">
                <AlertTriangle size={16} />
                <div>
                  <strong>Cannot Import — Missing Required Columns</strong>
                  <p className="detail" style={{ marginTop: 2 }}>
                    Map the following required field(s):{" "}
                    <code>{missingRequired.join(", ")}</code>.
                    {missingRequired.includes("audio")
                      ? " If this dataset has no audio column, switch Category to Text below."
                      : ""}
                  </p>
                </div>
              </div>
            ) : needsConsent || needsName ? (
              <div role="status" className="studio-readiness warn">
                <AlertTriangle size={16} />
                <div>
                  <strong>Mapping OK — Complete Dataset Settings Below</strong>
                  <p className="detail" style={{ marginTop: 2 }}>
                    All required columns ({Array.from(requiredFields).join(", ")}) are mapped. Remaining{" "}
                    <code>Unmapped</code> fields are optional or auto-generated.
                    {needsName ? " Enter a Dataset Name." : ""}
                    {needsConsent ? " Check the consent confirmation below to enable import." : ""}
                  </p>
                </div>
              </div>
            ) : (
              <div role="status" className="studio-readiness ready">
                <CheckCircle2 size={16} />
                <div>
                  <strong>Ready to Import</strong>
                  <p className="detail" style={{ marginTop: 2 }}>
                    All required columns ({Array.from(requiredFields).join(", ")}) are mapped and valid. Remaining{" "}
                    <code>Unmapped</code> fields are optional or auto-generated, so you can safely proceed.
                  </p>
                </div>
              </div>
            )}
            <div className="studio-fields">
              {Object.entries(inspection.mapping).map(([field, column]) => {
                const isRequired = requiredFields.has(field);
                const isMissing = isRequired && !column;
                return (
                  <label key={field}>
                    <span className="studio-field-label-row">
                      <span>{field}</span>
                      {isRequired && (
                        <span className={`studio-required-tag ${isMissing ? "missing" : "ok"}`}>
                          {isMissing ? "Required" : "Mapped"}
                        </span>
                      )}
                    </span>
                    <select
                      className={isMissing ? "studio-select-missing" : undefined}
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
                        <option key={option} value={option}>
                          {option}
                        </option>
                      ))}
                    </select>
                  </label>
                );
              })}
            </div>
            <p className="detail" style={{ marginTop: 12 }}>
              Showing first {inspection.preview.length} of {inspection.count} rows
              {mode === "huggingface" ? " (HF Reference · not saved to Google Drive)" : " (Will save to Google Drive on Publish)"}
            </p>
            <div className="table-wrap" style={{ marginTop: 8 }}>
              <table>
                <thead>
                  <tr>
                    {inspection.columns.map((column) => (
                      <th key={column} scope="col">
                        {column}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {inspection.preview.map((row, index) => (
                    <tr key={index}>
                      {inspection.columns.map((column) => (
                        <td key={column}>{row[column]}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {isCreateMode && (
              <div style={{ marginTop: 16, paddingTop: 14, borderTop: "1px solid var(--border)" }}>
                <div className="panel-heading" style={{ marginBottom: 10 }}>
                  <h3 style={{ margin: 0 }}>Dataset Settings</h3>
                  <button
                    type="button"
                    className="studio-btn accent-outline sm"
                    onClick={autoFillSettings}
                  >
                    <Sparkles size={13} /> Auto-fill Settings
                  </button>
                </div>
                {autoFillNote && (
                  <p className="detail" style={{ marginBottom: 10, color: "var(--accent-hover)" }}>
                    {autoFillNote}
                  </p>
                )}
                <div className="studio-fields">
                  <label>
                    Dataset Name
                    <input
                      type="text"
                      maxLength={120}
                      placeholder="e.g. my-imported-dataset"
                      value={datasetName}
                      onChange={(e) => setDatasetName(e.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Category
                    <select
                      aria-label="Category"
                      value={newCategory}
                      onChange={(e) => {
                        const next = e.target.value as "Voice" | "Text";
                        setNewCategory(next);
                        if (next === "Text" && newPurpose === "stt") setNewPurpose("dialogue");
                      }}
                    >
                      <option value="Voice">Voice</option>
                      <option value="Text">Text</option>
                    </select>
                  </label>
                  <label>
                    Evaluation Purpose
                    <select
                      aria-label="Evaluation Purpose"
                      value={newPurpose}
                      onChange={(e) => setNewPurpose(e.target.value)}
                    >
                      <option value="dialogue">Multi-turn Dialogue</option>
                      <option value="response">Single Response</option>
                      <option value="task">Task / Tool Execution</option>
                      {newCategory === "Voice" && <option value="stt">Speech Recognition (STT)</option>}
                    </select>
                  </label>
                  <label>
                    Language
                    <input
                      type="text"
                      maxLength={40}
                      value={newLanguage}
                      onChange={(e) => setNewLanguage(e.target.value)}
                      required
                    />
                  </label>
                </div>
                {newCategory === "Voice" && (
                  <label className="studio-check">
                    <input
                      type="checkbox"
                      checked={newConsent}
                      onChange={(e) => setNewConsent(e.target.checked)}
                    />
                    <span>I confirm this dataset uses synthetic data or test audio with explicit storage &amp; evaluation consent.</span>
                  </label>
                )}
              </div>
            )}
            <div className="studio-actions">
              <button type="button" className="studio-btn primary" disabled={!canImport} onClick={applyImport}>
                <Upload size={14} /> {isCreateMode ? `Create & Import ${inspection.count} Rows` : `Import ${inspection.count} Rows`}
              </button>
            </div>
          </>
        )}
      </fieldset>
      {busy && (
        <div role="status" aria-live="polite" className="studio-status-bar">
          <div className="studio-status-bar-head">
            <span className="studio-status-bar-label">
              <Loader2 size={14} className="studio-spin" />
              <span>{busyLabel || "Processing..."}</span>
            </span>
            <span className="studio-status-bar-elapsed">{busySeconds}s</span>
          </div>
          <div className="studio-progress-track" aria-hidden="true">
            <div className="studio-progress-fill" />
          </div>
        </div>
      )}
      {error && (
        <div role="alert" className="studio-banner error" style={{ marginTop: 12 }}>
          {error}
        </div>
      )}
    </section>
  );
}
