import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          primary: "var(--brand-primary)",
          accent: "var(--brand-accent)",
          surface: "var(--brand-surface)",
          danger: "var(--brand-danger)",
          success: "var(--brand-success)",
          warning: "var(--brand-warning)",
        },
      },
    },
  },
  plugins: [],
};

export default config;
