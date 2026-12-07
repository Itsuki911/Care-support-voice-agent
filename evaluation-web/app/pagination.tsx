import Link from "next/link";

export function paginate<T>(rows: T[], requested: string | string[] | undefined, pageSize = 25) {
  const total = Math.max(1, Math.ceil(rows.length / pageSize));
  const value = typeof requested === "string" ? Number(requested) : 1;
  const page = Number.isSafeInteger(value) ? Math.max(1, Math.min(total, value)) : 1;
  return { page, total, rows: rows.slice((page - 1) * pageSize, page * pageSize) };
}

export function Pages({
  page,
  total,
  path,
  q,
  params,
}: {
  page: number;
  total: number;
  path: string;
  q?: string;
  params?: Record<string, string | undefined>;
}) {
  if (total <= 1) return null;
  const href = (n: number) => {
    const search = new URLSearchParams();
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        if (v && v.trim()) search.set(k, v.trim());
      }
    } else if (q) {
      search.set("q", q);
    }
    search.set("page", String(n));
    return `${path}?${search}`;
  };
  return (
    <nav className="observation-list-pages" aria-label="Pagination">
      {page > 1 && <Link href={href(page - 1)}>Previous</Link>}
      <span>{page} / {total}</span>
      {page < total && <Link href={href(page + 1)}>Next</Link>}
    </nav>
  );
}
