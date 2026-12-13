import { NextRequest, NextResponse } from "next/server";

const LIMIT = 32 * 1024 * 1024;
type Context = { params: Promise<{ path: string[] }> };

async function proxy(request: NextRequest, context: Context) {
  const { path } = await context.params;
  const token = process.env.DATASET_STUDIO_TOKEN;
  if (!token) return NextResponse.json({ detail: "Dataset Studio の接続設定が必要です。" }, { status: 503 });
  if (path.some(segment => !/^[\w-]+$/.test(segment))) {
    return NextResponse.json({ detail: "Invalid resource" }, { status: 400 });
  }

  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  let body: Uint8Array<ArrayBuffer> | undefined;
  if (request.method === "POST") {
    const host = request.headers.get("host");
    const origin = request.headers.get("origin");
    if (!origin || !host || ![`http://${host}`, `https://${host}`].includes(origin) || request.headers.get("sec-fetch-site") === "cross-site") {
      return NextResponse.json({ detail: "同一オリジンから操作してください。" }, { status: 403 });
    }
    const reader = request.body?.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    if (reader) {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > LIMIT) {
          await reader.cancel();
          return NextResponse.json({ detail: "32 MiB 以下のファイルを指定してください。" }, { status: 413 });
        }
        chunks.push(value);
      }
    }
    body = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) {
      body.set(chunk, offset);
      offset += chunk.length;
    }
    headers["Content-Type"] = request.headers.get("content-type") || "application/json";
    headers["Content-Length"] = String(size);
  }
  try {
    const base = (process.env.DATASET_STUDIO_API_URL || "http://127.0.0.1:8011").replace(/\/+$/, "");
    const upstream = await fetch(`${base}/studio/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`, {
      method: request.method, headers, body, cache: "no-store", signal: AbortSignal.timeout(240_000),
    });
    return new NextResponse(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") || "application/json",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return NextResponse.json({ detail: "Dataset Studio API に接続できません。" }, { status: 503 });
  }
}

export const GET = proxy;
export const POST = proxy;
