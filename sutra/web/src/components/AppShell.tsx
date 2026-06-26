import { Link, useRouterState } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { useCatalogueSummary } from "@/lib/queries";
import { useTheme, type Theme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { CommandPalette } from "@/components/CommandPalette";
import { Cheatsheet } from "@/components/Cheatsheet";
import { LeftPane } from "@/components/LeftPane";
import { useSplitter } from "@/lib/useSplitter";
import { fmtShortcut, MOD_KEY } from "@/lib/platform";
import { DialogProvider } from "@/lib/dialog";

// ChatPanel pulls in markdown + katex + codemirror autocomplete — heavy.
// Defer it until the user actually opens the panel so the home page
// bundle stays small.
const ChatPanel = lazy(() =>
  import("@/components/ChatPanel").then((m) => ({ default: m.ChatPanel })),
);

/** True when the active element is a text-entry control where shortcuts
 *  like `?` would otherwise eat the user's typed characters. */
function isTypingTarget(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  const tag = t.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    t.isContentEditable
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [chatOpen,    setChatOpen]    = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [sheetOpen,   setSheetOpen]   = useState(false);
  const split = useSplitter({
    storageKey: "sutra:left-pane-width",
    initial: 220, min: 180, max: 420,
  });

  // ⌘K → palette · ⌘J → assistant · ? → cheatsheet · ⌘B → toggle left pane.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (mod && e.key.toLowerCase() === "j") {
        e.preventDefault();
        setChatOpen((v) => !v);
        return;
      }
      if (mod && e.key.toLowerCase() === "b") {
        e.preventDefault();
        split.toggle();
        return;
      }
      if (e.key === "?" && !mod && !e.altKey && !isTypingTarget(e.target)) {
        e.preventDefault();
        setSheetOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [split]);

  // When collapsed the pane shrinks to a thin rail; when hidden it's
  // zero-width. We pick "rail" mode so the user can still see the section
  // letters and click to expand.
  const leftWidth = split.collapsed ? 36 : split.width;

  return (
    <DialogProvider>
      <div className="min-h-screen flex flex-col bg-paper text-ink">
        <TopBar onToggleChat={() => setChatOpen((v) => !v)} chatOpen={chatOpen} />
        <div className="flex-1 flex min-h-0">
          <aside
            style={{ width: leftWidth }}
            className="shrink-0 flex flex-col"
          >
            <LeftPane collapsed={split.collapsed} />
          </aside>
          {/* 4-px drag handle that widens on hover. Cursor changes via
              the global style flip in useSplitter while dragging. */}
          <div
            {...split.handleProps}
            onDoubleClick={split.toggle}
            className="w-1 shrink-0 cursor-col-resize bg-rule hover:bg-accent transition-colors"
            title={split.collapsed ? `Drag to expand · ${fmtShortcut("b")} to toggle`
                                   : `Drag to resize · double-click or ${fmtShortcut("b")} to collapse`}
          />
          <main className="flex-1 min-w-0 overflow-x-auto">
            <div className="px-6 py-6">{children}</div>
          </main>
        </div>
        <Footer onShowCheatsheet={() => setSheetOpen(true)} />
        <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
        <Cheatsheet     open={sheetOpen}   onClose={() => setSheetOpen(false)} />
        {chatOpen && (
          <Suspense fallback={null}>
            <ChatPanel open={chatOpen} onClose={() => setChatOpen(false)} />
          </Suspense>
        )}
      </div>
    </DialogProvider>
  );
}

function TopBar({
  onToggleChat,
  chatOpen,
}: {
  onToggleChat: () => void;
  chatOpen: boolean;
}) {
  const summary = useCatalogueSummary();
  const cat = summary.data?.catalogue;
  const stale = summary.data?.stale.total ?? 0;
  const staleByKind = summary.data?.stale.by_kind ?? {};
  const path = useRouterState({ select: (s) => s.location.pathname });
  const staleTooltip = Object.entries(staleByKind)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${k}: ${n}`)
    .join("\n") || `${stale} stale artifacts`;

  return (
    <header className="border-b border-rule bg-paper">
      <div className="px-6 h-12 flex items-center gap-8">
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
          <NavLink to="/"           label="Sweeps"    active={path === "/"} />
          <NavLink to="/plots"      label="Plots"     active={path.startsWith("/plots")} />
          <NavLink to="/resources"  label="Resources" active={path.startsWith("/resources")} />
        </nav>

        <div className="ml-auto flex items-center gap-4 text-[12px]">
          {stale > 0 && (
            <Link
              to="/"
              search={{ filter: "stale" }}
              className="inline-flex items-center gap-1.5 px-2 py-0.5 mono text-[11px] text-accent bg-accent-tint hover:bg-accent hover:text-paper transition-colors"
              title={`${staleTooltip}\n\nClick to filter sweeps to stale-only`}
            >
              <span className="block w-1.5 h-1.5 bg-accent" />
              {stale} stale
            </Link>
          )}
          <button
            type="button"
            onClick={onToggleChat}
            title={`Toggle the assistant (${fmtShortcut("j")})`}
            className={cn(
              "mono text-[10.5px] uppercase tracking-wider border h-7 px-2 inline-flex items-center leading-none transition-colors",
              chatOpen
                ? "border-accent text-accent bg-accent-tint"
                : "border-rule text-ink-fade hover:text-ink hover:border-ink-soft",
            )}
          >
            assistant
            <span className="ml-1.5 text-ink-fade/70 normal-case">{MOD_KEY}J</span>
          </button>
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
  const { theme, set } = useTheme();
  const options: { value: Theme; label: string; icon: React.ReactNode }[] = [
    {
      value: "light",
      label: "Light",
      icon: (
        <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">
          <circle cx="8" cy="8" r="3" />
          <line x1="8" y1="1.5" x2="8" y2="3" />
          <line x1="8" y1="13" x2="8" y2="14.5" />
          <line x1="1.5" y1="8" x2="3" y2="8" />
          <line x1="13" y1="8" x2="14.5" y2="8" />
          <line x1="3.4" y1="3.4" x2="4.5" y2="4.5" />
          <line x1="11.5" y1="11.5" x2="12.6" y2="12.6" />
          <line x1="3.4" y1="12.6" x2="4.5" y2="11.5" />
          <line x1="11.5" y1="4.5" x2="12.6" y2="3.4" />
        </svg>
      ),
    },
    {
      value: "sepia",
      label: "Sepia",
      // open-book glyph
      icon: (
        <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4">
          <path d="M2 3.5h4.5a1.5 1.5 0 0 1 1.5 1.5v8a1 1 0 0 1-1-1V4.5a1 1 0 0 0-1-1H2v9" />
          <path d="M14 3.5H9.5A1.5 1.5 0 0 0 8 5v8a1 1 0 0 0 1-1V4.5a1 1 0 0 1 1-1h4v9" />
        </svg>
      ),
    },
    {
      value: "dark",
      label: "Dark",
      icon: (
        <svg width="13" height="13" viewBox="0 0 16 16" fill="none">
          <path
            d="M13 9.6A5.5 5.5 0 0 1 6.4 3a5.5 5.5 0 1 0 6.6 6.6z"
            fill="currentColor"
          />
        </svg>
      ),
    },
  ];
  return (
    <div className="inline-flex border border-rule" role="group" aria-label="Theme">
      {options.map((o, i) => {
        const active = theme === o.value;
        return (
          <button
            key={o.value}
            onClick={() => set(o.value)}
            aria-label={`${o.label} mode`}
            aria-pressed={active}
            title={`${o.label} mode`}
            className={cn(
              "flex items-center justify-center w-7 h-7",
              "transition-colors",
              i > 0 && "border-l border-rule",
              active
                ? "bg-paper-2 text-ink"
                : "text-ink-fade hover:text-ink hover:bg-paper-2/60",
            )}
          >
            {o.icon}
          </button>
        );
      })}
    </div>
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

function Footer({ onShowCheatsheet }: { onShowCheatsheet: () => void }) {
  return (
    <footer className="border-t border-rule">
      <div className="px-6 h-8 flex items-center gap-4 mono text-[10.5px] text-ink-fade tracking-wide uppercase">
        <span>SUTRA · research catalogue</span>
        <a
          href="/docs/api/"
          target="_blank"
          rel="noreferrer"
          className="hover:text-ink transition-colors"
          title="Auto-generated Python SDK reference"
        >
          api docs ↗
        </a>
        <button
          type="button"
          onClick={onShowCheatsheet}
          className="hover:text-ink transition-colors uppercase tracking-wide"
          title="Show keyboard shortcuts (?)"
        >
          shortcuts <span className="text-ink-fade/70 normal-case">?</span>
        </button>
        <span className="ml-auto">v0.x</span>
      </div>
    </footer>
  );
}
