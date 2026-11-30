import Link from "next/link";

export function paginate<T>(rows: T[], requested: string | string[] | undefined, pageSize = 25) {
  const total = Math.max(1, Math.ceil(rows.length / pageSize));
  const value = typeof requested === "string" ? Number(requested) : 1;
  const page = Number.isSafeInteger(value) ? Math.max(1, Math.min(total, value)) : 1;
  return { page, total, rows: rows.slice((page - 1) * pageSize, page * pageSize) };
}
export function Pages({ page, total, path, q }: { page: number; total: number; path: string; q?: string }) {
  if (total <= 1) return null;
  const href = (n: number) => { const search = new URLSearchParams(); if (q) search.set("q", q); search.set("page", String(n)); return `${path}?${search}`; };
  return <nav className="observation-list-pages" aria-label="検索結果のページ">{page > 1 && <Link href={href(page - 1)}>前へ</Link>}<span>{page} / {total}</span>{page < total && <Link href={href(page + 1)}>次へ</Link>}</nav>;
}
