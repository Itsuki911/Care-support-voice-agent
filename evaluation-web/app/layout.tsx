import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ThemeProvider } from "./components/theme-provider";
import "./style.css";

export const metadata: Metadata = {
  title: "Dashboard | Voice Agent Lab",
  description: "Voice Agent observability, evaluation, safety testing, and configuration platform",
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>
        <ThemeProvider
          attribute="data-theme"
          defaultTheme="light"
          enableSystem={false}
          disableTransitionOnChange
        >
          {children}
        </ThemeProvider>
      </body>
    </html>
  );
}
