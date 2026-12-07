import { NextRequest, NextResponse } from "next/server";

const INSIGHTS_API_BASE = (process.env.INSIGHTS_API_BASE_URL || "http://127.0.0.1:8010").replace(/\/+$/, "");

function buildTargetUrl(segments: string[], search: string): string | null {
  if (!segments.length || segments.some((s) => !s || s === "." || s === ".." || s.includes("/"))) {
    return null;
  }
  const joined = segments.map(encodeURIComponent).join("/");
  return `${INSIGHTS_API_BASE}/insights/${joined}${search}`;
}

async function proxyRequest(request: NextRequest, params: Promise<{ path: string[] }>) {
  const { path } = await params;
  const target = buildTargetUrl(path, request.nextUrl.search);
  if (!target) {
    return NextResponse.json({ detail: "Invalid insights API path" }, { status: 400 });
  }

  try {
    const init: RequestInit = {
      method: request.method,
      cache: "no-store",
      signal: AbortSignal.timeout(30000),
      headers: { Accept: "application/json" },
    };
    if (request.method === "POST") {
      const bodyText = await request.text();
      if (bodyText) {
        init.body = bodyText;
        (init.headers as Record<string, string>)["Content-Type"] = "application/json";
      }
    }
    const upstream = await fetch(target, init);
    const text = await upstream.text();
    return new NextResponse(text, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") || "application/json",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return NextResponse.json(
      {
        error: "insights_engine_unavailable",
        detail: `Cannot connect to Insights Engine (${INSIGHTS_API_BASE}). Start it with: uv --directory insights-engine run uvicorn insights_engine.main:app --port 8010`,
      },
      { status: 503 }
    );
  }
}

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}

export async function POST(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(request, context.params);
}
