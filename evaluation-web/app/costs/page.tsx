import Sidebar from "../sidebar";
import { getMonthlyCostOverview } from "./cost-data";
import CostView from "./cost-view";
import "./costs.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Cost | Voice Agent Lab" };

export default async function CostsPage({
  searchParams,
}: {
  searchParams: Promise<{ month?: string }>;
}) {
  const { month } = await searchParams;
  const initialData = await getMonthlyCostOverview(month);

  return (
    <div className="shell">
      <Sidebar section="costs" />
      <CostView initialData={initialData} />
    </div>
  );
}
