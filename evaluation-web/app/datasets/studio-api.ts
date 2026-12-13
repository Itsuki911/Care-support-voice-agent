export type Issue = { severity: "FAIL" | "WARNING"; row: number | null; message: string };
export type Summary = {
  status: string; turns: number; conversations: number; duration_ms: number; complete: number | null;
};
export type Validation = Summary & { issues: Issue[] };
export type Turn = {
  conversation_id: string; turn_id: string; turn_index: number; reference_text: string; language: string;
  audio_id?: string | null; unresolved_audio?: string; expected_output?: string; expected_intent?: string;
  expected_tool_calls?: string[]; environment?: string; speaker_id?: string; noise_level?: string;
  difficulty?: string; tags?: string[]; conversation_expected?: string;
};
export type HfReference = {
  repo_id: string | null;
  config: string | null;
  split: string | null;
  revision: string | null;
  max_rows: number | null;
};
export type Version = {
  id: string; dataset_id: string; number: number; name: string; description: string;
  category: "Voice" | "Text"; purpose: string; language: string; state: string; source: string;
  storage?: "google_drive" | "huggingface";
  hf_reference?: HfReference | null;
  revision: number; summary: Summary; validation: Validation | null; run_count?: number;
};
export type Detail = Version & {
  rows: Turn[]; history: { id: string; number: number; state: string }[];
  runs: { id: string; state: string }[];
};

export async function studio<T>(path: string, data?: object): Promise<T> {
  const options: RequestInit = { cache: "no-store" };
  if (data !== undefined) {
    options.method = "POST";
    options.body = data instanceof FormData ? data : JSON.stringify(data);
    if (!(data instanceof FormData)) options.headers = { "Content-Type": "application/json" };
  }
  const response = await fetch(`/api/studio/${path}`, options);
  const payload = await response.json();
  if (!response.ok) {
    const message = Array.isArray(payload.detail)
      ? payload.detail.map((item: { loc: string[]; msg: string }) => `${item.loc.slice(1).join(".")} ${item.msg}`).join(" / ")
      : payload.detail;
    throw new Error(message || "Dataset Studio の操作に失敗しました。");
  }
  return payload as T;
}

export const versionPath = (id: string) => `versions/${encodeURIComponent(id)}`;
export const versionLink = (id: string) => `/datasets/${encodeURIComponent(id)}`;
export const executionLink = (id: string) => `/evaluations/execute?version=${encodeURIComponent(id)}`;
export const resultLink = (id: string) => `/evaluations/execute?run=${encodeURIComponent(id)}`;
export const errorText = (error: unknown) => error instanceof Error ? error.message : "操作に失敗しました。";
