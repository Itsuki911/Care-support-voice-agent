import type { Observation } from "./real-data";

export function observationCost(o: Observation): number | null {
  const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && v >= 0;
  const components = [o.inputCost, o.outputCost].filter(finite);
  const componentTotal = components.length ? components.reduce((a, b) => a + b, 0) : null;
  if (finite(o.totalCost) && o.totalCost > 0) return o.totalCost;
  if (componentTotal !== null && componentTotal > 0) return componentTotal;
  const detail = o.costDetails;
  if (detail) {
    if (finite(detail.total) && detail.total > 0) return detail.total;
    const values = Object.entries(detail).filter(([key, value]) => key !== "total" && finite(value)).map(([, value]) => value);
    if (values.some(v => v > 0)) return values.reduce((a, b) => a + b, 0);
  }
  if (finite(o.totalCost)) return o.totalCost;
  if (componentTotal !== null) return componentTotal;
  if (detail && Object.values(detail).some(finite)) return 0;
  return null;
}
