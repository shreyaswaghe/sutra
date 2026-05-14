/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        serif: ['"IBM Plex Serif"', "Iowan Old Style", "Georgia", "serif"],
        sans: ['"IBM Plex Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        paper:   "hsl(var(--paper))",
        "paper-2": "hsl(var(--paper-2))",
        ink:     "hsl(var(--ink))",
        "ink-soft": "hsl(var(--ink-soft))",
        "ink-fade": "hsl(var(--ink-fade))",
        rule:    "hsl(var(--rule))",
        "rule-strong": "hsl(var(--rule-strong))",
        accent:  "hsl(var(--accent))",
        "accent-tint": "hsl(var(--accent-tint))",
        positive: "hsl(var(--positive))",
        warning: "hsl(var(--warning))",
        status: {
          running:    "hsl(var(--status-running))",
          completed:  "hsl(var(--status-completed))",
          harvested:  "hsl(var(--status-harvested))",
          failed:     "hsl(var(--status-failed))",
          pending:    "hsl(var(--status-pending))",
          submitted:  "hsl(var(--status-submitted))",
        },

        // shadcn passthrough
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 0.5px)",
        sm: "1px",
      },
      letterSpacing: {
        tightest: "-0.04em",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};
