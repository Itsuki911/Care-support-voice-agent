export type CostCategory = "voice_llm" | "voice_memory" | "deepeval" | "insights";

export type CostEntry = {
  id: string;
  timestamp: string;
  category: CostCategory;
  model: string;
  costUsd: number;
  inputTokens: number;
  outputTokens: number;
  source: "measured" | "estimated";
  referenceId?: string;
};

export type ModelPrice = {
  input_per_million: number;
  output_per_million: number;
  cached_input_per_million?: number;
  cache_creation_input_per_million?: number;
};

export type CategoryBreakdown = {
  category: CostCategory;
  label: string;
  costUsd: number;
  count: number;
  inputTokens: number;
  outputTokens: number;
  share: number;
};

export type ModelBreakdown = {
  model: string;
  category: CostCategory;
  categoryLabel: string;
  costUsd: number;
  count: number;
  inputTokens: number;
  outputTokens: number;
  measuredCount: number;
  estimatedCount: number;
};

export type DailyCostPoint = {
  date: string; // YYYY-MM-DD
  label: string; // MM/DD
  voiceAgent: number;
  deepeval: number;
  insights: number;
  total: number;
};

export type MonthlySummary = {
  month: string; // YYYY-MM
  voiceLlm: number;
  voiceMemory: number;
  voiceAgent: number;
  deepeval: number;
  insights: number;
  total: number;
  entryCount: number;
};

export type SourceStatus = {
  langfuse: "connected" | "fallback" | "unavailable";
  localExports: number;
  insights: "connected" | "unavailable";
};

export type MonthlyCostOverview = {
  generatedAt: string;
  currentMonth: string;
  selectedMonth: string;
  previousMonth: string;
  availableMonths: string[];
  totalCost: number;
  previousMonthTotalCost: number | null;
  measuredCost: number;
  estimatedCost: number;
  voiceAgentCost: number;
  deepevalCost: number;
  insightsCost: number;
  allTimeTotalCost: number;
  allTimeEntryCount: number;
  categories: CategoryBreakdown[];
  models: ModelBreakdown[];
  dailyTrend: DailyCostPoint[];
  monthlyHistory: MonthlySummary[];
  recentEntries: CostEntry[];
  sources: SourceStatus;
};

export const CATEGORY_LABELS: Record<CostCategory, string> = {
  voice_llm: "Voice Agent (LLM)",
  voice_memory: "Voice Agent (Memory)",
  deepeval: "DeepEval Judge",
  insights: "Insights Agent",
};

export const DEFAULT_PRICES: Record<string, ModelPrice> = {
  "openai/gpt-6-luna": { input_per_million: 0.4, output_per_million: 1.6, cached_input_per_million: 0.1 },
  "anthropic/claude-haiku-5.5": { input_per_million: 1.0, output_per_million: 5.0, cached_input_per_million: 0.1 },
  "anthropic/claude-sonnet-4.5": { input_per_million: 3.0, output_per_million: 15.0, cached_input_per_million: 0.3 },
  "openai/gpt-4o-mini": { input_per_million: 0.15, output_per_million: 0.6 },
  "openai/gpt-4.1-mini": { input_per_million: 0.4, output_per_million: 1.6 },
  "google/gemini-2.5-flash": { input_per_million: 0.15, output_per_million: 0.6 },
};

export function jstMonthKey(input: Date | string): string | null {
  const date = input instanceof Date ? input : new Date(input);
  if (!Number.isFinite(date.getTime())) return null;
  const formatted = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(date);
  return formatted.slice(0, 7);
}

export function jstDayKey(input: Date | string): string | null {
  const date = input instanceof Date ? input : new Date(input);
  if (!Number.isFinite(date.getTime())) return null;
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Tokyo" }).format(date);
}

export function isValidMonthKey(month?: string | null): month is string {
  if (!month || !/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) return false;
  return true;
}

export function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

export function daysInMonth(month: string): number {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m, 0)).getUTCDate();
}

export function lookupModelPrice(model: string | null | undefined, prices: Record<string, ModelPrice>): ModelPrice | null {
  if (!model) return null;
  const trimmed = model.trim();
  if (!trimmed) return null;
  if (prices[trimmed]) return prices[trimmed];
  const lower = trimmed.toLowerCase();
  for (const [key, value] of Object.entries(prices)) {
    if (key.toLowerCase() === lower) return value;
  }
  const stripped = lower.replace(/^openrouter\//, "");
  for (const [key, value] of Object.entries(prices)) {
    const k = key.toLowerCase();
    if (k === stripped || k.endsWith(`/${stripped}`) || stripped.endsWith(`/${k}`)) return value;
  }
  return null;
}

export function estimateCostFromTokens(
  model: string | null | undefined,
  inputTokens: number,
  outputTokens: number,
  prices: Record<string, ModelPrice>,
): number | null {
  if (inputTokens <= 0 && outputTokens <= 0) return null;
  const price = lookupModelPrice(model, prices);
  if (!price) return null;
  const cost = (inputTokens * price.input_per_million + outputTokens * price.output_per_million) / 1_000_000;
  return Number.isFinite(cost) && cost >= 0 ? cost : null;
}

export function aggregateMonthlyCosts(
  entries: CostEntry[],
  options: {
    requestedMonth?: string | null;
    now?: Date;
    sources?: SourceStatus;
  } = {},
): MonthlyCostOverview {
  const now = options.now ?? new Date();
  const currentMonth = jstMonthKey(now) ?? "2026-01";

  const byMonth = new Map<string, CostEntry[]>();
  for (const entry of entries) {
    if (!Number.isFinite(entry.costUsd) || entry.costUsd < 0) continue;
    const month = jstMonthKey(entry.timestamp);
    if (!month) continue;
    const list = byMonth.get(month) ?? [];
    list.push(entry);
    byMonth.set(month, list);
  }

  const monthSet = new Set<string>([currentMonth, ...byMonth.keys()]);
  if (isValidMonthKey(options.requestedMonth)) {
    monthSet.add(options.requestedMonth);
  }
  const availableMonths = [...monthSet].sort((a, b) => b.localeCompare(a));
  const selectedMonth = isValidMonthKey(options.requestedMonth) ? options.requestedMonth : currentMonth;
  const previousMonth = shiftMonth(selectedMonth, -1);

  const selectedEntries = (byMonth.get(selectedMonth) ?? []).slice().sort((a, b) => b.timestamp.localeCompare(a.timestamp));
  const previousEntries = byMonth.get(previousMonth);

  const sumCost = (list: CostEntry[]) => list.reduce((sum, item) => sum + item.costUsd, 0);

  const totalCost = sumCost(selectedEntries);
  const previousMonthTotalCost = previousEntries && previousEntries.length > 0 ? sumCost(previousEntries) : null;
  const measuredCost = sumCost(selectedEntries.filter((e) => e.source === "measured"));
  const estimatedCost = sumCost(selectedEntries.filter((e) => e.source === "estimated"));

  const categoryOrder: CostCategory[] = ["voice_llm", "voice_memory", "deepeval", "insights"];
  const categories: CategoryBreakdown[] = categoryOrder.map((category) => {
    const items = selectedEntries.filter((e) => e.category === category);
    const costUsd = sumCost(items);
    return {
      category,
      label: CATEGORY_LABELS[category],
      costUsd,
      count: items.length,
      inputTokens: items.reduce((s, e) => s + e.inputTokens, 0),
      outputTokens: items.reduce((s, e) => s + e.outputTokens, 0),
      share: totalCost > 0 ? costUsd / totalCost : 0,
    };
  });

  const voiceLlmCost = categories.find((c) => c.category === "voice_llm")?.costUsd ?? 0;
  const voiceMemoryCost = categories.find((c) => c.category === "voice_memory")?.costUsd ?? 0;
  const voiceAgentCost = voiceLlmCost + voiceMemoryCost;
  const deepevalCost = categories.find((c) => c.category === "deepeval")?.costUsd ?? 0;
  const insightsCost = categories.find((c) => c.category === "insights")?.costUsd ?? 0;

  const modelMap = new Map<string, ModelBreakdown>();
  for (const entry of selectedEntries) {
    const modelName = entry.model || "unknown";
    const key = `${entry.category}::${modelName}`;
    const existing = modelMap.get(key) ?? {
      model: modelName,
      category: entry.category,
      categoryLabel: CATEGORY_LABELS[entry.category],
      costUsd: 0,
      count: 0,
      inputTokens: 0,
      outputTokens: 0,
      measuredCount: 0,
      estimatedCount: 0,
    };
    existing.costUsd += entry.costUsd;
    existing.count += 1;
    existing.inputTokens += entry.inputTokens;
    existing.outputTokens += entry.outputTokens;
    if (entry.source === "measured") existing.measuredCount += 1;
    else existing.estimatedCount += 1;
    modelMap.set(key, existing);
  }
  const models = [...modelMap.values()].sort((a, b) => b.costUsd - a.costUsd || b.count - a.count);

  const totalDays = daysInMonth(selectedMonth);
  const dailyMap = new Map<string, DailyCostPoint>();
  for (let day = 1; day <= totalDays; day++) {
    const dd = String(day).padStart(2, "0");
    const date = `${selectedMonth}-${dd}`;
    dailyMap.set(date, {
      date,
      label: `${selectedMonth.slice(5)}/${dd}`,
      voiceAgent: 0,
      deepeval: 0,
      insights: 0,
      total: 0,
    });
  }
  for (const entry of selectedEntries) {
    const day = jstDayKey(entry.timestamp);
    const point = day ? dailyMap.get(day) : undefined;
    if (!point) continue;
    if (entry.category === "voice_llm" || entry.category === "voice_memory") {
      point.voiceAgent += entry.costUsd;
    } else if (entry.category === "deepeval") {
      point.deepeval += entry.costUsd;
    } else if (entry.category === "insights") {
      point.insights += entry.costUsd;
    }
    point.total += entry.costUsd;
  }
  const dailyTrend = [...dailyMap.values()];

  const monthlyHistory: MonthlySummary[] = [...availableMonths]
    .sort((a, b) => a.localeCompare(b))
    .map((month) => {
      const list = byMonth.get(month) ?? [];
      const voiceLlm = sumCost(list.filter((e) => e.category === "voice_llm"));
      const voiceMemory = sumCost(list.filter((e) => e.category === "voice_memory"));
      const deepeval = sumCost(list.filter((e) => e.category === "deepeval"));
      const insights = sumCost(list.filter((e) => e.category === "insights"));
      return {
        month,
        voiceLlm,
        voiceMemory,
        voiceAgent: voiceLlm + voiceMemory,
        deepeval,
        insights,
        total: voiceLlm + voiceMemory + deepeval + insights,
        entryCount: list.length,
      };
    });

  const allTimeTotalCost = monthlyHistory.reduce((sum, m) => sum + m.total, 0);
  const allTimeEntryCount = monthlyHistory.reduce((sum, m) => sum + m.entryCount, 0);

  return {
    generatedAt: now.toISOString(),
    currentMonth,
    selectedMonth,
    previousMonth,
    availableMonths,
    totalCost,
    previousMonthTotalCost,
    measuredCost,
    estimatedCost,
    voiceAgentCost,
    deepevalCost,
    insightsCost,
    allTimeTotalCost,
    allTimeEntryCount,
    categories,
    models,
    dailyTrend,
    monthlyHistory,
    recentEntries: selectedEntries.slice(0, 50),
    sources: options.sources ?? { langfuse: "unavailable", localExports: 0, insights: "unavailable" },
  };
}
