import { Link, useRouterState } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { useCatalogueSummary } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen flex flex-col bg-paper text-ink">
      <TopBar />
      <main className="flex-1">
        <div className="mx-auto max-w-[1280px] px-8 py-10">{children}</div>
      </main>
      <Footer />
    </div>
  );
}

function TopBar() {
  const summary = useCatalogueSummary();
  const cat = summary.data?.catalogue;
  const stale = summary.data?.stale.total ?? 0;
  const path = useRouterState({ select: (s) => s.location.pathname });

  return (
    <header className="border-b border-rule bg-paper">
      <div className="mx-auto max-w-[1280px] px-8 h-14 flex items-center gap-8">
        <Link
          to="/"
          className="flex items-baseline gap-2.5 group"
        >
          <span className="serif text-[1.35rem] leading-none tracking-tightest font-semibold text-ink group-hover:text-accent transition-colors">
            Sutra
          </span>
          <span className="mono text-[10px] uppercase tracking-[0.18em] text-ink-fade pt-px">
            {cat?.name ?? "—"}
          </span>
        </Link>

        <nav className="flex items-center gap-7 text-[13px] font-medium ml-2">
          <NavLink to="/"        label="Sweeps"   active={path === "/"} />
          <NavLink to="/plots"   label="Plots"    active={path.startsWith("/plots")} />
          <a
            href="/legacy/"
            className="text-ink-fade hover:text-ink transition-colors"
            title="The previous Dash UI — kept until Phase 3 finishes"
          >
            Legacy
          </a>
        </nav>

        <div className="ml-auto flex items-center gap-4 text-[12px]">
          {stale > 0 && (
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 mono text-[11px] text-accent bg-accent-tint">
              <span className="block w-1.5 h-1.5 bg-accent" />
              {stale} stale
            </span>
          )}
          <span className="mono text-[11px] text-ink-fade">
            {summary.isLoading ? "···" : `n=${summary.data?.sweeps.length ?? 0}`}
          </span>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}

function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const dark = theme === "dark";
  return (
    <button
      onClick={toggle}
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      title={dark ? "Switch to light mode" : "Switch to dark mode"}
      className="
        flex items-center justify-center
        w-7 h-7 -mr-1
        border border-rule text-ink-soft
        hover:text-ink hover:border-ink-soft
        transition-colors
      "
    >
      <svg
        width="14"
        height="14"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
      >
        {dark ? (
          // Sun glyph
          <g>
            <circle cx="8" cy="8" r="3" />
            <line x1="8" y1="1.5" x2="8" y2="3" />
            <line x1="8" y1="13" x2="8" y2="14.5" />
            <line x1="1.5" y1="8" x2="3" y2="8" />
            <line x1="13" y1="8" x2="14.5" y2="8" />
            <line x1="3.4" y1="3.4" x2="4.5" y2="4.5" />
            <line x1="11.5" y1="11.5" x2="12.6" y2="12.6" />
            <line x1="3.4" y1="12.6" x2="4.5" y2="11.5" />
            <line x1="11.5" y1="4.5" x2="12.6" y2="3.4" />
          </g>
        ) : (
          // Crescent moon
          <path
            d="M13 9.6A5.5 5.5 0 0 1 6.4 3a5.5 5.5 0 1 0 6.6 6.6z"
            fill="currentColor"
            stroke="none"
          />
        )}
      </svg>
    </button>
  );
}

function NavLink({ to, label, active }: { to: string; label: string; active: boolean }) {
  return (
    <Link
      to={to}
      className={
        "relative tracking-tight transition-colors " +
        (active ? "text-ink" : "text-ink-fade hover:text-ink")
      }
    >
      {label}
      {active && (
        <span className="absolute -bottom-[15px] left-0 right-0 h-px bg-accent" />
      )}
    </Link>
  );
}

function Footer() {
  return (
    <footer className="border-t border-rule">
      <div className="mx-auto max-w-[1280px] px-8 h-10 flex items-center justify-between mono text-[10.5px] text-ink-fade tracking-wide uppercase">
        <span>SUTRA · research catalogue</span>
        <span>v0.x · phase 3 in progress</span>
      </div>
    </footer>
  );
}
