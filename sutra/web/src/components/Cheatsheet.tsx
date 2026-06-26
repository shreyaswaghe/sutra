import { useEffect } from "react";
import { fmtShortcut, MOD_KEY } from "@/lib/platform";

type Row    = { keys: string; desc: string };
type Group  = { title: string; rows: Row[] };

// Two visual columns so the whole cheatsheet fits on one screen at any
// reasonable viewport. Order within each column is intentional — left
// holds the always-on global + the two most-used per-page sets; right
// holds the more specialised editors.

const LEFT: Group[] = [
  {
    title: "Global",
    rows: [
      { keys: fmtShortcut("k"), desc: "Quick jump (sweep, run, plot, resource)" },
      { keys: fmtShortcut("j"), desc: "Toggle assistant panel" },
      { keys: fmtShortcut("b"), desc: "Toggle left pane" },
      { keys: "?",              desc: "Show this cheatsheet" },
      { keys: "Esc",            desc: "Close overlay / popup" },
    ],
  },
  {
    title: "Run table (sweep detail)",
    rows: [
      { keys: "j  /  k",        desc: "Move row focus down / up" },
      { keys: "↵",              desc: "Open the focused run" },
      { keys: `${MOD_KEY} ↵`,   desc: "Open in new tab" },
      { keys: "G",              desc: "Jump to last row" },
      { keys: "/",              desc: "Focus the search box" },
      { keys: "b",              desc: "Toggle bookmark on focused run" },
    ],
  },
  {
    title: "Run detail",
    rows: [
      { keys: "j  /  →",        desc: "Next run (in current sort)" },
      { keys: "k  /  ←",        desc: "Previous run" },
      { keys: "c",              desc: "Copy run UUID" },
      { keys: "b",              desc: "Toggle bookmark" },
    ],
  },
];

const RIGHT: Group[] = [
  {
    title: "Plot detail",
    rows: [
      { keys: "e",              desc: "Open the full editor" },
      { keys: "r",              desc: "Re-render (refetch)" },
      { keys: fmtShortcut("d"), desc: "Delete this plot" },
    ],
  },
  {
    title: "Code-plot editor",
    rows: [
      { keys: `${MOD_KEY} ↵`,   desc: "Run preview" },
      { keys: fmtShortcut("s"), desc: "Save" },
      { keys: "Tab",            desc: "Autocomplete · accept · indent" },
      { keys: `${MOD_KEY} /`,   desc: "Toggle comment (CodeMirror default)" },
    ],
  },
  {
    title: "Assistant (when open)",
    rows: [
      { keys: `${MOD_KEY} ⇧ N`, desc: "Start a new chat" },
      { keys: fmtShortcut("s"), desc: "Save the current chat as a session" },
    ],
  },
];

export function Cheatsheet({
  open, onClose,
}: { open: boolean; onClose: () => void }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "?") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-ink/40 backdrop-blur-sm flex items-center justify-center"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Keyboard shortcuts"
        className="bg-paper border border-rule p-6 w-full max-w-[800px] mx-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="eyebrow mb-4">keyboard shortcuts</div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
          <Column groups={LEFT} />
          <Column groups={RIGHT} />
        </div>
      </div>
    </div>
  );
}

function Column({ groups }: { groups: Group[] }) {
  return (
    <div className="space-y-4">
      {groups.map((g) => (
        <div key={g.title}>
          <div className="eyebrow text-ink-fade mb-1.5">{g.title}</div>
          <dl className="space-y-0.5">
            {g.rows.map((row, i) => (
              <div key={i} className="flex items-baseline gap-3 py-0.5">
                <kbd className="mono text-[11px] px-2 py-0.5 border border-rule bg-paper-2 min-w-[64px] text-center text-ink shrink-0">
                  {row.keys}
                </kbd>
                <span className="text-[12.5px] text-ink-soft leading-snug">{row.desc}</span>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </div>
  );
}
