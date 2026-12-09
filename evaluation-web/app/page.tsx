import { getDashboard } from "./dashboard-data";
import { getMonthlyCostOverview } from "./costs/cost-data";
import { cookies } from "next/headers";
import DashboardView from "./dashboard-view";

export const dynamic = "force-dynamic";
export default async function Dashboard({ searchParams }: { searchParams: Promise<{ from?: string; to?: string }> }) {
  const { from, to } = await searchParams;
  const jar = await cookies();
  const [data, monthlyCost] = await Promise.all([
    getDashboard(from ?? jar.get("dashboard_from")?.value, to ?? jar.get("dashboard_to")?.value),
    getMonthlyCostOverview(),
  ]);
  return <DashboardView data={data} monthlyCost={monthlyCost} />;
}
