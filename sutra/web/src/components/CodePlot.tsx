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
}

export interface CodePlotProps {
  uuid: string;
  initialSource: string;
  sweepUuids: string[] | null;
  /** Layout — 'card' is the embedded-in-page detail view, 'full' is the
   *  pop-out /edit route with a larger editor pane. */
  layout?: "card" | "full";
  /** Called when the user clicks Save. The parent persists to DB. */
  onSave: (source: string) => Promise<void>;
}

const STARTER_SNIPPET = `# df: one row per run, columns are params + scalar observables + meta.
# load_array(name): (n_runs, T) ndarray for array_1d/2d observables.
# fig, ax already created at the configured figsize/dpi.
sub = df[df.status == "completed"]
if "result.lyapunov" in sub.columns:
    ax.scatter(sub.rho, sub["result.lyapunov"], s=30)
    ax.set_xlabel("rho"); ax.set_ylabel("Lyapunov")
    ax.axhline(0, color="black", lw=0.5)
else:
    ax.text(0.5, 0.5, "df columns: " + ", ".join(df.columns),
            ha="center", va="center", transform=ax.transAxes, fontsize=8)
    ax.set_axis_off()
`;

export function CodePlot({
  uuid, initialSource, sweepUuids, layout = "card", onSave,
}: CodePlotProps) {
  const [source, setSource] = useState(initialSource || STARTER_SNIPPET);
  const [imgUrl, setImgUrl] = useState<string | null>(null);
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

  // Release the previous blob URL whenever a new one supersedes it.
  useEffect(() => {
    return () => {
      if (lastUrlRef.current) URL.revokeObjectURL(lastUrlRef.current);
    };
  }, []);

  const runMutation = useMutation({
    mutationFn: () =>
      api.renderCodePlotPreview(uuid, { source, sweep_uuids: sweepUuids }),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      if (lastUrlRef.current) URL.revokeObjectURL(lastUrlRef.current);
      lastUrlRef.current = url;
      setImgUrl(url);
      setErr(null);
    },
    onError: (e: unknown) => {
      // CodePlotError shape thrown by api.renderCodePlotPreview
      if (e && typeof e === "object" && "message" in e && "traceback" in e) {
        setErr(e as CodePlotError);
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

  // Cmd-Enter / Ctrl-Enter runs the preview.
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

  // Auto-run on mount once the editor extension is ready, so the user sees
  // the current saved render without having to press Run.
  useEffect(() => {
    if (extReady && !imgUrl) run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extReady]);

  const editorPaneClass =
    layout === "full" ? "h-[70vh]" : "h-[300px]";
  const splitClass =
    layout === "full"
      ? "grid grid-cols-1 xl:grid-cols-[1fr_1fr] gap-4"
      : "space-y-3";

  return (
    <div className={splitClass}>
      <section className="border border-rule bg-paper flex flex-col min-h-0">
        <header className="flex items-center gap-2 px-3 py-1.5 border-b border-rule bg-paper-2/40 mono text-[10.5px] uppercase tracking-wider text-ink-soft">
          <span>source</span>
          <span className="text-ink-fade/70">Python · matplotlib · seaborn</span>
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
        <div className={cn("min-h-0 flex-1 overflow-auto", editorPaneClass)}>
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
          <details
            open
            className="border-t border-rule bg-accent-tint/40"
          >
            <summary className="cursor-pointer px-3 py-1.5 mono text-[11px] text-accent uppercase tracking-wider">
              error · {err.message}
              {err.line_no != null && (
                <span className="text-ink-fade ml-2">line {err.line_no}</span>
              )}
            </summary>
            {err.traceback && (
              <pre className="mono text-[10.5px] text-ink-soft px-3 py-2 whitespace-pre-wrap leading-tight">
                {err.traceback}
              </pre>
            )}
          </details>
        )}
      </section>

      <section className="border border-rule bg-paper flex flex-col">
        <header className="px-3 py-1.5 border-b border-rule bg-paper-2/40 mono text-[10.5px] uppercase tracking-wider text-ink-soft">
          rendered
        </header>
        <div className="flex-1 flex items-center justify-center p-4 min-h-[200px]">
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
