"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { resultLink, studio } from "../datasets/studio-api";

type Entry = {
  id: string; name: string; number: number; state: string; second_approved_at: string;
  actual: number; estimate: string | null; unconfirmed_calls: number;
};

export default function StudioRuns({ month, costs = false }: { month?: string; costs?: boolean }) {
  const [runs, setRuns] = useState<Entry[]>();
  useEffect(() => {
    let mounted = true;
    studio<Entry[]>("runs").then(data => { if (mounted) setRuns(data); }).catch(() => undefined);
    return () => { mounted = false; };
  }, []);

  const rows = runs?.filter(run => !month || new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Tokyo", month: "2-digit", year: "numeric",
  }).format(new Date(run.second_approved_at)) === month);
  if (!rows?.length) return null;

  return <section className="card panel">
    <h2>{costs ? "Dataset 評価の費用" : "Dataset 評価実行"}</h2>
    <div className="table-wrap"><table>
      <thead><tr><th scope="col">Dataset</th><th scope="col">状態</th>
        <th scope="col">推定上限（USD）</th><th scope="col">記録済み実績（USD）</th><th scope="col">未確定</th></tr></thead>
      <tbody>{rows.map(run => <tr key={run.id}><td><Link href={resultLink(run.id)}>
        {run.name} · v{run.number}
      </Link></td><td>{run.state}</td><td>{run.estimate ?? "—"}</td>
        <td>{run.actual}</td><td>{run.unconfirmed_calls}</td></tr>)}</tbody>
    </table></div>
  </section>;
}
