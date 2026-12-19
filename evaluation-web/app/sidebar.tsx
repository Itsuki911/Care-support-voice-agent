"use client";

import Link from "next/link";
import { useState } from "react";
import {
  Activity, AudioLines, BarChart3, Brain, Clock3, Cpu, Database, DollarSign, FileCheck2, FileText, GitCompareArrows,
  House, Menu, MessageCircle, Settings, Shield, SlidersHorizontal, Sparkles, Tag, TrendingUp, X,
} from "lucide-react";
import ThemeToggle from "./components/theme-toggle";

const groups = [
  {
    label: "OBSERVABILITY",
    items: [
      [MessageCircle, "Sessions"],
      [TrendingUp, "Traces"],
      [Sparkles, "Insights"],
      [BarChart3, "Evaluations"],
      [BarChart3, "Eval Monitoring"],
      [Brain, "Memory"],
      [Cpu, "Hardware"],
      [DollarSign, "Cost"],
    ],
  },
  {
    label: "SAFETY",
    items: [[Shield, "Safety Evaluation"]],
  },
  {
    label: "CONFIGURATION",
    items: [
      [SlidersHorizontal, "Agent Settings"],
      [FileText, "Evaluator Settings"],
      [Shield, "Safety Settings"],
      [Activity, "Observability Settings"],
      [Clock3, "Config History"],
    ],
  },
  {
    label: "DATA & EXPERIMENTS",
    items: [
      [Database, "Datasets"],
      [FileCheck2, "Scenarios"],
      [GitCompareArrows, "Experiments"],
    ],
  },
  {
    label: "OPERATIONS",
    items: [
      [Tag, "Annotations"],
      [Clock3, "Run History"],
    ],
  },
] as const;

const destinations: Record<string, { section: string; href: string } | undefined> = {
  "Sessions": { section: "sessions", href: "/sessions" },
  "Traces": { section: "traces", href: "/traces" },
  "Insights": { section: "insights", href: "/insights" },
  "Eval Monitoring": { section: "evaluator-monitoring", href: "/evaluators/monitoring" },
  "Memory": { section: "memory", href: "/memory" },
  "Hardware": { section: "hardware", href: "/hardware" },
  "Evaluations": { section: "evaluations", href: "/evaluations" },
  "Cost": { section: "costs", href: "/costs" },
  "Safety Evaluation": { section: "safety", href: "/safety" },
  "Agent Settings": { section: "agent-config", href: "/config/agent" },
  "Evaluator Settings": { section: "evaluator-config", href: "/config/evaluator" },
  "Safety Settings": { section: "safety-config", href: "/config/safety" },
  "Observability Settings": { section: "observability-config", href: "/config/observability" },
  "Config History": { section: "config-history", href: "/config/history" },
  "Datasets": { section: "datasets", href: "/datasets" },
  "Scenarios": { section: "scenarios", href: "/scenarios" },
  "Experiments": { section: "experiments", href: "/experiments" },
  "Annotations": { section: "annotations", href: "/annotations" },
  "Run History": { section: "runs", href: "/runs" },
};

export default function Sidebar({ section }: { section: "dashboard" | "sessions" | "traces" | "insights" | "evaluations" | "evaluator-monitoring" | "memory" | "hardware" | "costs" | "safety" | "agent-config" | "evaluator-config" | "safety-config" | "observability-config" | "config-history" | "datasets" | "scenarios" | "annotations" | "experiments" | "runs" }) {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <aside className={mobileOpen ? "nav-open" : undefined}>
      <div className="brand-row">
        <div className="brand">
          <AudioLines size={36} />
          <span>{section !== "dashboard" ? "Voice Agent Lab" : <>Voice Agent<br />Evaluation Platform</>}</span>
        </div>
        <button
          type="button"
          className="mobile-nav-toggle"
          aria-expanded={mobileOpen}
          aria-label="Toggle navigation menu"
          onClick={() => setMobileOpen((prev) => !prev)}
        >
          {mobileOpen ? <X size={16} /> : <Menu size={16} />}
          <span>Menu</span>
        </button>
      </div>
      <ThemeToggle />
      <nav aria-label="Main navigation">
        <Link
          className={section === "dashboard" ? "current" : "nav-item"}
          href="/"
          aria-current={section === "dashboard" ? "page" : undefined}
          onClick={() => setMobileOpen(false)}
        >
          <House /> Dashboard
        </Link>
        {groups.map(({ label, items }) => (
          <div className="nav-group" key={label}>
            <div className="nav-label">{label}</div>
            {items.map(([Icon, name]) => {
              const destination = destinations[name];
              if (!destination) return <div className="nav-item" key={name}><Icon />{name}</div>;
              const active = section === destination.section;
              return (
                <Link
                  key={name}
                  className={active ? "current" : "nav-item"}
                  href={destination.href}
                  aria-current={active ? "page" : undefined}
                  onClick={() => setMobileOpen(false)}
                >
                  <Icon />{name}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>
      <div className="nav-footer">
        <div className="nav-footer-meta"><Settings size={16} /> Settings</div>
      </div>
    </aside>
  );
}
