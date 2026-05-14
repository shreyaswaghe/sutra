import { useEffect, useState } from "react";

export type Theme = "light" | "sepia" | "dark";
export const THEMES: Theme[] = ["light", "sepia", "dark"];
const KEY = "sutra:theme";

function read(): Theme {
  if (typeof window === "undefined") return "light";
  const stored = window.localStorage.getItem(KEY);
  if (stored === "light" || stored === "sepia" || stored === "dark") return stored;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function apply(theme: Theme) {
  const root = document.documentElement;
  root.classList.remove("sepia", "dark");
  if (theme === "sepia" || theme === "dark") root.classList.add(theme);
  root.style.colorScheme = theme === "dark" ? "dark" : "light";
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => read());

  useEffect(() => {
    apply(theme);
    window.localStorage.setItem(KEY, theme);
  }, [theme]);

  // Apply once on mount in case useState init didn't run (SSR-safe).
  useEffect(() => {
    apply(read());
  }, []);

  const cycle = () =>
    setTheme((t) => THEMES[(THEMES.indexOf(t) + 1) % THEMES.length]);

  return { theme, set: setTheme, cycle };
}
