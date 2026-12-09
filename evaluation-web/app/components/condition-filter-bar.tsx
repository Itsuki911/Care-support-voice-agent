"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CalendarDays, ChevronDown, Search, SlidersHorizontal, X } from "lucide-react";

export type ConditionSpec =
  | {
      type: "dateRange";
      key: string;
      label: string;
      fromParam: string;
      toParam: string;
    }
  | {
      type: "select";
      key: string;
      label: string;
      param: string;
      options: { value: string; label: string }[];
    }
  | {
      type: "numberRange";
      key: string;
      label: string;
      minParam: string;
      maxParam: string;
      step?: string;
      min?: string;
      max?: string;
      unit?: string;
      placeholderMin?: string;
      placeholderMax?: string;
    };

type Props = {
  actionPath: string;
  searchPlaceholder: string;
  initialValues: Record<string, string>;
  conditions: ConditionSpec[];
  extraLinks?: { href: string; label: string }[];
};

function summarizeCondition(spec: ConditionSpec, values: Record<string, string>): string | null {
  if (spec.type === "dateRange") {
    const f = values[spec.fromParam]?.trim();
    const t = values[spec.toParam]?.trim();
    if (!f && !t) return null;
    if (f && t) return `${f} – ${t}`;
    if (f) return `From ${f}`;
    return `Until ${t}`;
  }
  if (spec.type === "select") {
    const v = values[spec.param]?.trim();
    if (!v) return null;
    const found = spec.options.find((opt) => opt.value === v);
    return found ? found.label : v;
  }
  const minVal = values[spec.minParam]?.trim();
  const maxVal = values[spec.maxParam]?.trim();
  if (!minVal && !maxVal) return null;
  const u = spec.unit || "";
  if (minVal && maxVal) return `${u}${minVal} – ${u}${maxVal}`;
  if (minVal) return `≥ ${u}${minVal}`;
  return `≤ ${u}${maxVal}`;
}

export default function ConditionFilterBar({
  actionPath,
  searchPlaceholder,
  initialValues,
  conditions,
  extraLinks,
}: Props) {
  const router = useRouter();
  const [values, setValues] = useState<Record<string, string>>(initialValues);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setValues(initialValues);
  }, [initialValues]);

  useEffect(() => {
    function handleOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpenKey(null);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  function navigateWith(next: Record<string, string>) {
    const search = new URLSearchParams();
    for (const [k, v] of Object.entries(next)) {
      const trimmed = v?.trim();
      if (trimmed) search.set(k, trimmed);
    }
    const qs = search.toString();
    router.push(qs ? `${actionPath}?${qs}` : actionPath);
  }

  function handleSearchSubmit(event: React.FormEvent) {
    event.preventDefault();
    setOpenKey(null);
    navigateWith(values);
  }

  function handleApplyCondition() {
    setOpenKey(null);
    navigateWith(values);
  }

  function handleClearSingle(spec: ConditionSpec) {
    const next = { ...values };
    if (spec.type === "dateRange") {
      delete next[spec.fromParam];
      delete next[spec.toParam];
    } else if (spec.type === "select") {
      delete next[spec.param];
    } else {
      delete next[spec.minParam];
      delete next[spec.maxParam];
    }
    setValues(next);
    setOpenKey(null);
    navigateWith(next);
  }

  function handleClearAll() {
    setValues({});
    setOpenKey(null);
    router.push(actionPath);
  }

  const hasAnyFilter = Object.values(values).some((v) => v && v.trim() !== "");

  return (
    <div className="condition-bar" ref={containerRef}>
      <form className="condition-search-row" onSubmit={handleSearchSubmit}>
        <input
          type="search"
          aria-label="Search"
          className="condition-search-input"
          placeholder={searchPlaceholder}
          value={values.q || ""}
          onChange={(e) => setValues((prev) => ({ ...prev, q: e.target.value }))}
        />
        <button type="submit" className="condition-btn-primary">
          <Search size={14} style={{ verticalAlign: "-2px", marginRight: 5 }} />
          Search
        </button>
        <button
          type="button"
          className="condition-btn-ghost"
          onClick={handleClearAll}
          disabled={!hasAnyFilter}
        >
          Clear Filters
        </button>
        {extraLinks?.map((link) => (
          <Link key={link.href} href={link.href} className="condition-btn-ghost">
            {link.label}
          </Link>
        ))}
      </form>

      <div className="condition-chips" role="group" aria-label="Filter conditions">
        {conditions.map((spec) => {
          const summary = summarizeCondition(spec, values);
          const isOpen = openKey === spec.key;
          return (
            <div className="condition-chip-wrap" key={spec.key}>
              <button
                type="button"
                className={`condition-chip ${summary ? "active" : ""}`}
                aria-expanded={isOpen}
                onClick={() => setOpenKey(isOpen ? null : spec.key)}
              >
                {spec.type === "dateRange" ? (
                  <CalendarDays size={13} />
                ) : (
                  <SlidersHorizontal size={13} />
                )}
                <span>{spec.label}</span>
                {summary && <span>: {summary}</span>}
                <ChevronDown size={13} />
              </button>

              {isOpen && (
                <div className="condition-popover" role="dialog" aria-label={`${spec.label} filter`}>
                  <div className="condition-popover-title">{spec.label}</div>

                  {spec.type === "dateRange" && (
                    <>
                      <label>
                        Start Date (JST)
                        <input
                          type="date"
                          value={values[spec.fromParam] || ""}
                          onChange={(e) =>
                            setValues((prev) => ({ ...prev, [spec.fromParam]: e.target.value }))
                          }
                        />
                      </label>
                      <label>
                        End Date (JST)
                        <input
                          type="date"
                          value={values[spec.toParam] || ""}
                          onChange={(e) =>
                            setValues((prev) => ({ ...prev, [spec.toParam]: e.target.value }))
                          }
                        />
                      </label>
                    </>
                  )}

                  {spec.type === "select" && (
                    <label>
                      Value
                      <select
                        value={values[spec.param] || ""}
                        onChange={(e) =>
                          setValues((prev) => ({ ...prev, [spec.param]: e.target.value }))
                        }
                      >
                        <option value="">All</option>
                        {spec.options.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}

                  {spec.type === "numberRange" && (
                    <div className="condition-range-pair">
                      <label>
                        Min
                        <input
                          type="number"
                          step={spec.step || "any"}
                          min={spec.min}
                          max={spec.max}
                          placeholder={spec.placeholderMin || "No min"}
                          value={values[spec.minParam] || ""}
                          onChange={(e) =>
                            setValues((prev) => ({ ...prev, [spec.minParam]: e.target.value }))
                          }
                        />
                      </label>
                      <label>
                        Max
                        <input
                          type="number"
                          step={spec.step || "any"}
                          min={spec.min}
                          max={spec.max}
                          placeholder={spec.placeholderMax || "No max"}
                          value={values[spec.maxParam] || ""}
                          onChange={(e) =>
                            setValues((prev) => ({ ...prev, [spec.maxParam]: e.target.value }))
                          }
                        />
                      </label>
                    </div>
                  )}

                  <div className="condition-popover-actions">
                    {summary && (
                      <button
                        type="button"
                        className="condition-btn-ghost"
                        onClick={() => handleClearSingle(spec)}
                      >
                        <X size={12} style={{ verticalAlign: "-1px", marginRight: 3 }} />
                        Reset
                      </button>
                    )}
                    <button
                      type="button"
                      className="condition-btn-primary"
                      onClick={handleApplyCondition}
                    >
                      Apply
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
