import { NextRequest, NextResponse } from "next/server";
import { getMonthlyCostOverview } from "../../costs/cost-data";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const month = request.nextUrl.searchParams.get("month");
  const overview = await getMonthlyCostOverview(month);
  return NextResponse.json(overview, {
    headers: {
      "Cache-Control": "no-store",
    },
  });
}
