import os from "node:os";
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

export async function GET() {
  const cpus = os.cpus();
  const totalMemBytes = os.totalmem();
  const freeMemBytes = os.freemem();
  const usedMemBytes = Math.max(0, totalMemBytes - freeMemBytes);
  const usedPct = totalMemBytes > 0 ? Math.round((usedMemBytes / totalMemBytes) * 1000) / 10 : 0;

  return NextResponse.json(
    {
      host: {
        platform: `${os.platform()} (${os.arch()})`,
        release: os.release(),
        uptimeSeconds: Math.floor(os.uptime()),
        cpuModel: cpus[0]?.model ?? "Unknown CPU",
        cpuCores: cpus.length,
        loadAvg: os.loadavg().map((v) => Math.round(v * 100) / 100),
        totalMemGiB: Math.round((totalMemBytes / 1024 ** 3) * 100) / 100,
        usedMemGiB: Math.round((usedMemBytes / 1024 ** 3) * 100) / 100,
        freeMemGiB: Math.round((freeMemBytes / 1024 ** 3) * 100) / 100,
        memUsedPct: usedPct,
      },
      executorPolicy: {
        minWorkers: 1,
        maxWorkers: 4,
        maxQueueSize: 64,
        dynamicScaling: true,
        priorityOrder: [
          "1. SAFETY_AUDIO",
          "2. DIALOG_INFERENCE",
          "3. AUDIO_FEATURE",
          "4. BATCH_ANALYTICS",
        ],
      },
      sampledAt: new Date().toISOString(),
    },
    { headers: { "Cache-Control": "no-store" } },
  );
}
