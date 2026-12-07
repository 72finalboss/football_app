import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        obsidian: {
          950: "#090A0C",
          900: "#0D0F13",
          850: "#12151B",
          800: "#171B22",
          700: "#222732",
          600: "#323947",
        },
        pitch: {
          950: "#090A0C",
          900: "#0D0F13",
          850: "#12151B",
          800: "#171B22",
          700: "#222732",
          600: "#323947",
        },
        prob: {
          home: "#10B981",
          draw: "#9CA3AF",
          away: "#F59E0B",
          danger: "#F43F5E",
          amber: "#F59E0B",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "Plus Jakarta Sans", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "JetBrains Mono", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;
