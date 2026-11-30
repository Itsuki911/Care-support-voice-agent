import "server-only";
import { execFile, spawn } from "node:child_process";
import { resolve } from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
const root = resolve(process.cwd(), "../Test-LiveKit");
const pythonBin =
  process.platform === "win32"
    ? resolve(root, ".venv/Scripts/python.exe")
    : resolve(root, ".venv/bin/python");
const bridgeScript = resolve(root, "trace_session_bridge.py");

export type ConversationTurn = {
  id: string;
  user_id?: string;
  role: string;
  content: string;
  created_at: string | null;
  trace_id?: string | null;
  trace_span_id?: string | null;
  livekit_item_id?: string | null;
  source?: string;
};

export type ConversationResponse = {
  session_id: string;
  source: string;
  messages: ConversationTurn[];
};

export type AnnotationRecord = {
  id: string;
  target_type: string;
  target_id: string;
  actor: string;
  comment: string;
  label: string;
  manual_score: number | null;
  state: string;
  revision: number;
  created_at: string | null;
};

const pyEnv = { ...process.env, PYTHONUTF8: "1", PYTHONIOENCODING: "utf-8" };

export async function getSessionConversations(sessionId?: string): Promise<ConversationResponse> {
  if (!sessionId) {
    return { session_id: "", source: "セッションID未紐付け", messages: [] };
  }
  try {
    const { stdout } = await execFileAsync(pythonBin, [bridgeScript, "conversations", sessionId], {
      cwd: root,
      env: pyEnv,
      timeout: 12000,
      maxBuffer: 2 * 1024 * 1024,
    });
    return JSON.parse(stdout) as ConversationResponse;
  } catch {
    return { session_id: sessionId, source: "取得失敗", messages: [] };
  }
}

export async function getAnnotations(filter?: {
  targetType?: string;
  targetId?: string;
}): Promise<AnnotationRecord[]> {
  try {
    const args = [bridgeScript, "list-annotations"];
    if (filter?.targetType) args.push("--target-type", filter.targetType);
    if (filter?.targetId) args.push("--target-id", filter.targetId);
    const { stdout } = await execFileAsync(pythonBin, args, {
      cwd: root,
      env: pyEnv,
      timeout: 12000,
      maxBuffer: 2 * 1024 * 1024,
    });
    const parsed = JSON.parse(stdout) as { items?: AnnotationRecord[] };
    return Array.isArray(parsed.items) ? parsed.items : [];
  } catch {
    return [];
  }
}

export async function createAnnotationInDb(payload: {
  target_type: string;
  target_id: string;
  label: string;
  state: string;
  manual_score: number | null;
  comment: string;
  actor?: string;
}): Promise<AnnotationRecord> {
  return new Promise((resolvePromise, rejectPromise) => {
    const child = spawn(pythonBin, [bridgeScript, "add-annotation"], {
      cwd: root,
      env: pyEnv,
      stdio: ["pipe", "pipe", "pipe"],
    });
    let out = "";
    let err = "";
    child.stdout.on("data", (chunk: Buffer) => {
      out += chunk.toString("utf8");
    });
    child.stderr.on("data", (chunk: Buffer) => {
      err += chunk.toString("utf8");
    });
    child.on("error", (e) => rejectPromise(e));
    child.on("close", (code) => {
      if (code !== 0) {
        rejectPromise(new Error(err || `bridge exited with code ${code}`));
        return;
      }
      try {
        resolvePromise(JSON.parse(out) as AnnotationRecord);
      } catch (e) {
        rejectPromise(e);
      }
    });
    child.stdin.write(JSON.stringify(payload));
    child.stdin.end();
  });
}
