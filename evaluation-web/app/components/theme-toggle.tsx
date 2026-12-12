"use client";

import { useEffect, useState } from "react";
import { Clock3, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

const MODES = [
  { id: "light", label: "Light", icon: Sun, title: "Always Light" },
  { id: "dark", label: "Dark", icon: Moon, title: "Always Dark" },
  { id: "auto", label: "Auto", icon: Clock3, title: "06:00–17:59 Light / 18:00–05:59 Dark" },
] as const;

type ThemeMode = (typeof MODES)[number]["id"];

function resolveByTimeOfDay(): "light" | "dark" {
  const hour = new Date().getHours();
  return hour >= 6 && hour < 18 ? "light" : "dark";
}

function applyEffectiveTheme(mode: string | undefined) {
  const effective = mode === "light" || mode === "dark" ? mode : resolveByTimeOfDay();
  document.documentElement.setAttribute("data-theme", effective);
  document.documentElement.style.colorScheme = effective;
}

export default function ThemeToggle() {
  const [mounted, setMounted] = useState(false);
  const { theme, setTheme } = useTheme();

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted) return;
    applyEffectiveTheme(theme);
    if (theme !== "auto" && theme !== undefined) return;
    const timer = window.setInterval(() => {
      applyEffectiveTheme("auto");
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [mounted, theme]);

  function selectTheme(next: ThemeMode) {
    setTheme(next);
    applyEffectiveTheme(next);
  }

  const active = mounted ? theme || "auto" : "auto";

  return (
    <div className="theme-segmented" role="group" aria-label="Color theme">
      {MODES.map(({ id, label, icon: Icon, title }) => {
        const selected = mounted && active === id;
        return (
          <button
            key={id}
            type="button"
            className="theme-seg-btn"
            title={title}
            aria-pressed={selected}
            disabled={!mounted}
            onClick={() => selectTheme(id)}
          >
            <Icon size={13} />
            <span>{label}</span>
          </button>
        );
      })}
    </div>
  );
}
