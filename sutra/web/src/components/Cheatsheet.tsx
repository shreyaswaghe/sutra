import { useEffect } from "react";
import { fmtShortcut, MOD_KEY } from "@/lib/platform";

type Row =
  | { section: string }
  | { keys: string; desc: string };

const ROWS: Row[] = [
  { section: "Global" },
  { keys: fmtShortcut("k"), desc: "Quick jump (sweep, run, plot, resource)" },
  { keys: fmtShortcut("j"), desc: "Toggle assistant panel" },
  { keys: fmtShortcut("b"), desc: "Toggle left pane" },
  { keys: "?",              desc: "Show this cheatsheet" },
  { keys: "Esc",            desc: "Close overlay / popup" },
  { section: "Code-plot editor" },
  { keys: `${MOD_KEY} ↵`,   desc: "Run preview" },
  { keys: fmtShortcut("s"), desc: "Save" },
  { keys: "Tab",            desc: "Autocomplete · accept · indent" },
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
        className="bg-paper border border-rule p-6 max-w-md w-full mx-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="eyebrow mb-4">keyboard shortcuts</div>
        <dl className="space-y-1">
          {ROWS.map((row, i) =>
            "section" in row ? (
              <div
                key={i}
                className="eyebrow text-ink-fade pt-3 first:pt-0"
              >
                {row.section}
              </div>
            ) : (
              <div key={i} className="flex items-baseline gap-3 py-0.5">
                <kbd className="mono text-[11px] px-2 py-0.5 border border-rule bg-paper-2 min-w-[60px] text-center text-ink">
                  {row.keys}
                </kbd>
                <span className="text-[13px] text-ink-soft">{row.desc}</span>
              </div>
            ),
          )}
        </dl>
      </div>
    </div>
  );
}
