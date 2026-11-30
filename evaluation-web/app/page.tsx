import { getDashboard } from "./dashboard-data";
import { cookies } from "next/headers";
import DashboardView from "./dashboard-view";

export const dynamic = "force-dynamic";
export default async function Dashboard({ searchParams }: { searchParams: Promise<{ from?: string; to?: string }> }) {
  const { from, to } = await searchParams;
  const jar = await cookies();
  return <DashboardView data={await getDashboard(from ?? jar.get("dashboard_from")?.value, to ?? jar.get("dashboard_to")?.value)} />;
}
