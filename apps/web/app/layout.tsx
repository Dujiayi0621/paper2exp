import type { Metadata, Viewport } from "next";
import "@xyflow/react/dist/style.css";
import "./globals.css";

import { Providers } from "./providers";

export const metadata: Metadata = {
  title: {
    default: "Paper2Exp · 研究复现工作台",
    template: "%s · Paper2Exp",
  },
  description:
    "Paper2Exp：把论文创新点复现与消融实验做成可编排、可审批、可审计、可复现的 Web 流水线。",
};

export const viewport: Viewport = {
  themeColor: "#0f766e",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="font-sans antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
