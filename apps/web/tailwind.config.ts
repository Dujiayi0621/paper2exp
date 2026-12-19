import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          "-apple-system",
          "BlinkMacSystemFont",
          "Segoe UI",
          "PingFang SC",
          "Hiragino Sans GB",
          "Microsoft YaHei",
          "Noto Sans SC",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
        mono: [
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "Liberation Mono",
          "Courier New",
          "monospace",
        ],
      },
      boxShadow: {
        card: "0 1px 2px 0 rgb(15 23 42 / 0.04), 0 1px 3px 0 rgb(15 23 42 / 0.04)",
        raised:
          "0 18px 45px -22px rgb(15 23 42 / 0.28), 0 4px 12px -6px rgb(15 23 42 / 0.10)",
      },
      keyframes: {
        "gate-pulse": {
          "0%, 100%": { boxShadow: "0 0 0 0 rgb(245 158 11 / 0.35)" },
          "50%": { boxShadow: "0 0 0 8px rgb(245 158 11 / 0)" },
        },
        "soft-pulse": {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.45" },
        },
        "toast-in": {
          from: { opacity: "0", transform: "translateY(8px) scale(0.98)" },
          to: { opacity: "1", transform: "translateY(0) scale(1)" },
        },
        "fade-up": {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        shimmer: {
          "100%": { transform: "translateX(100%)" },
        },
      },
      animation: {
        "gate-pulse": "gate-pulse 1.8s ease-in-out infinite",
        "soft-pulse": "soft-pulse 1.6s ease-in-out infinite",
        "toast-in": "toast-in 220ms ease-out",
        "fade-up": "fade-up 260ms ease-out",
      },
    },
  },
  plugins: [],
};

export default config;
