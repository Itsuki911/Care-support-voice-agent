import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ThemeProvider } from "./components/theme-provider";
import "./style.css";

export const metadata: Metadata = {
  title: "Dashboard | Voice Agent Lab",
  description: "Voice Agent observability, evaluation, safety testing, and configuration platform",
};

const AUTO_THEME_BOOTSTRAP = `(function(){try{var k="voice-agent-lab-theme";var v=localStorage.getItem(k)||"auto";var h=new Date().getHours();var eff=(v==="light"||v==="dark")?v:(h>=6&&h<18?"light":"dark");document.documentElement.setAttribute("data-theme",eff);document.documentElement.style.colorScheme=eff;}catch(e){}})();`;

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: AUTO_THEME_BOOTSTRAP }} />
      </head>
      <body>
        <ThemeProvider
          attribute="data-theme-mode"
          defaultTheme="auto"
          themes={["light", "dark", "auto"]}
          enableSystem={false}
          storageKey="voice-agent-lab-theme"
          disableTransitionOnChange
        >
          {children}
        </ThemeProvider>
      </body>
    </html>
  );
}
