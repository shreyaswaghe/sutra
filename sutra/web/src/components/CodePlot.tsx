import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const CodeMirror = lazy(() =>
  import("@uiw/react-codemirror").then((m) => ({ default: m.default })),
);
const python = () =>
  import("@codemirror/lang-python").then((m) => m.python());

interface CodePlotError {
  message: string;
  traceback: string;
  line_no: number | null;
  stdout?: string;
}

export interface CodePlotProps {
  uuid: string;
  initialSource: string;
  sweepUuids: string[] | null;
  /** Layout — 'card' is the embedded-in-page detail view (side-by-side on
   *  wide viewports, stacked on narrow), 'full' is the pop-out /edit route
   *  with a larger editor pane. */
  layout?: "card" | "full";
  /** Called when the user clicks Save. The parent persists to DB. */
  onSave: (source: string) => Promise<void>;
}

/** Default snippet for a fresh code_plot. Aims to render *something* even
 *  on an empty catalogue — the fallback path drops a "available columns"
 *  text annotation so the user immediately sees what `df` contains. */
const STARTER_SNIPPET = `# df: one row per run in scope. Columns:
#   run_uuid, status, sweep_uuid, sweep_name, bookmarked, is_stale,
#   started_at, completed_at, notes, plus every parameter and scalar
#   observable flattened (e.g. "Re", "result.Cd").
#
# load_array(name): (n_runs, T) ndarray for array_1d/2d observables.
# fig, ax pre-created at the configured figsize + dpi.
# Available: plt, sns, np, pd, fig, ax, df, load_array.
# print() output appears in the stdout pane.

import numpy as np

# Pick the first numeric column with > 1 distinct value as x; first
# scalar observable starting with "result." as y. Edit freely.
def pick_xy(df):
    numeric = df.select_dtypes(include="number")
    x = next((c for c in numeric.columns if numeric[c].nunique() > 1), None)
    y = next((c for c in numeric.columns if c.startswith("result.")), None)
    return x, y

x, y = pick_xy(df)
print(f"rows={len(df)}  cols={list(df.columns)[:8]}…")
print(f"picked x={x!r} y={y!r}")

if x and y:
    sub = df.dropna(subset=[x, y])
    ax.scatter(sub[x], sub[y], s=20, alpha=0.8)
    ax.set_xlabel(x); ax.set_ylabel(y)
    ax.set_title(f"{y} vs {x}  (n={len(sub)})")
else:
    ax.text(0.5, 0.5,
            "no numeric columns found.\\n"
            f"df.columns:\\n{', '.join(df.columns)}",
            ha="center", va="center",
            transform=ax.transAxes, fontsize=9)
    ax.set_axis_off()
`;

export function CodePlot({
  uuid, initialSource, sweepUuids, layout = "card", onSave,
}: CodePlotProps) {
  const [source, setSource] = useState(initialSource || STARTER_SNIPPET);
  const [imgUrl, setImgUrl] = useState<string | null>(null);
  const [stdout, setStdout] = useState<string>("");
  const [err, setErr] = useState<CodePlotError | null>(null);
  const [dirty, setDirty] = useState(false);
  const lastUrlRef = useRef<string | null>(null);
  const pythonExt = useRef<unknown | null>(null);
  const [extReady, setExtReady] = useState(false);

  useEffect(() => {
    python().then((p) => {
      pythonExt.current = p;
      setExtReady(true);
    });
  }, []);

  useEffect(() => {
    return () => {
      if (lastUrlRef.current) URL.revokeObjectURL(lastUrlRef.current);
    };
  }, []);

  const runMutation = useMutation({
    mutationFn: () =>
      api.renderCodePlotPreview(uuid, { source, sweep_uuids: sweepUuids }),
    onSuccess: ({ blob, stdout }) => {
      const url = URL.createObjectURL(blob);
      if (lastUrlRef.current) URL.revokeObjectURL(lastUrlRef.current);
      lastUrlRef.current = url;
      setImgUrl(url);
      setStdout(stdout);
      setErr(null);
    },
    onError: (e: unknown) => {
      if (e && typeof e === "object" && "message" in e && "traceback" in e) {
        const err = e as CodePlotError;
        setErr(err);
        setStdout(err.stdout ?? "");
      } else {
        setErr({
          message: e instanceof Error ? e.message : String(e),
          traceback: "",
          line_no: null,
        });
      }
    },
  });

  const run = useCallback(() => runMutation.mutate(), [runMutation]);

  const saveMutation = useMutation({
    mutationFn: () => onSave(source),
    onSuccess: () => setDirty(false),
  });

  // Cmd-Enter / Ctrl-Enter runs the preview; Cmd-S saves.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        run();
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (dirty) saveMutation.mutate();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [run, dirty, saveMutation]);

  // Auto-render on mount so the user sees output immediately.
  useEffect(() => {
    if (extReady && !imgUrl) run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extReady]);

  // 'card' layout: side-by-side on ≥md, stacked under that.
  // 'full' layout: side-by-side on ≥xl, also stacked under that.
  const splitClass =
    layout === "full"
      ? "grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-4"
      : "grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-4";

  const editorHeight = layout === "full" ? "h-[70vh]" : "h-[460px]";

  return (
    <div className={splitClass}>
      {/* ── Editor pane (with stdout + error stacked below) ─────────── */}
      <section className="border border-rule bg-paper flex flex-col min-w-0">
        <header className="flex items-center gap-2 px-3 py-1.5 border-b border-rule bg-paper-2/40 mono text-[10.5px] uppercase tracking-wider text-ink-soft">
          <span>source</span>
          <span className="text-ink-fade/70 normal-case">
            Python · matplotlib · seaborn
          </span>
          {dirty && <span className="text-accent">●</span>}
          <button
            type="button"
            onClick={run}
            disabled={runMutation.isPending}
            className={cn(
              "ml-auto mono text-[10.5px] uppercase tracking-wider border px-2 h-6 leading-none transition-colors",
              runMutation.isPending
                ? "text-ink-fade/60 border-rule cursor-wait"
                : "text-ink border-ink-soft hover:bg-ink hover:text-paper",
            )}
            title="Run (⌘-Enter)"
          >
            {runMutation.isPending ? "rendering…" : "run ▸"}
          </button>
          <button
            type="button"
            onClick={() => saveMutation.mutate()}
            disabled={!dirty || saveMutation.isPending}
            className={cn(
              "mono text-[10.5px] uppercase tracking-wider border px-2 h-6 leading-none transition-colors",
              !dirty
                ? "text-ink-fade/40 border-rule cursor-not-allowed"
                : "text-accent border-accent hover:bg-accent hover:text-paper",
            )}
            title="Save (⌘-S)"
          >
            save
          </button>
        </header>
        <div className={cn("min-h-0 overflow-auto", editorHeight)}>
          <Suspense
            fallback={
              <div className="mono text-[11.5px] text-ink-fade p-3">
                loading editor…
              </div>
            }
          >
            {extReady && pythonExt.current ? (
              <CodeMirror
                value={source}
                onChange={(v) => {
                  setSource(v);
                  setDirty(true);
                }}
                height="100%"
                basicSetup={{
                  lineNumbers: true,
                  highlightActiveLine: true,
                  foldGutter: true,
                  bracketMatching: true,
                  closeBrackets: true,
                  indentOnInput: true,
                }}
                extensions={[pythonExt.current as never]}
                theme="light"
                style={{ fontSize: 13, height: "100%" }}
              />
            ) : null}
          </Suspense>
        </div>
        {err && (
          <details open className="border-t border-rule bg-accent-tint/40">
            <summary className="cursor-pointer px-3 py-1.5 mono text-[11px] text-accent uppercase tracking-wider">
              error · {err.message}
              {err.line_no != null && (
                <span className="text-ink-fade ml-2">line {err.line_no}</span>
              )}
            </summary>
            {err.traceback && (
              <pre className="mono text-[10.5px] text-ink-soft px-3 py-2 whitespace-pre-wrap leading-tight overflow-x-auto">
                {err.traceback}
              </pre>
            )}
          </details>
        )}
        {stdout && (
          <details
            open
            className="border-t border-rule bg-paper-2/40"
          >
            <summary className="cursor-pointer px-3 py-1.5 mono text-[10.5px] uppercase tracking-wider text-ink-soft">
              stdout
              <span className="ml-2 text-ink-fade tabular normal-case">
                {stdout.split("\n").length - 1} lines · {stdout.length} chars
              </span>
            </summary>
            <pre className="mono text-[10.5px] text-ink px-3 py-2 whitespace-pre-wrap leading-tight overflow-x-auto max-h-[200px]">
              {stdout}
            </pre>
          </details>
        )}
      </section>

      {/* ── Preview pane ───────────────────────────────────────────────── */}
      <section className="border border-rule bg-paper flex flex-col min-w-0">
        <header className="px-3 py-1.5 border-b border-rule bg-paper-2/40 mono text-[10.5px] uppercase tracking-wider text-ink-soft">
          rendered
        </header>
        <div className="flex-1 flex items-center justify-center p-4 min-h-[300px]">
          {imgUrl ? (
            <img
              src={imgUrl}
              alt="rendered plot"
              className="max-w-full max-h-[70vh] object-contain"
            />
          ) : runMutation.isPending ? (
            <div className="mono text-[11.5px] text-ink-fade">rendering…</div>
          ) : (
            <div className="mono text-[11.5px] text-ink-fade italic">
              press <kbd className="px-1 border border-rule">⌘-Enter</kbd> to
              render
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
