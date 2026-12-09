import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./style.css";

export const metadata: Metadata = {
  title: "Dashboard | Voice Agent Lab",
  description: "Voice Agent observability, evaluation, safety testing, and configuration platform",
};

export default function Layout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
