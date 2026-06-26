import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useDialog } from "@/lib/dialog";

const CodeMirror = lazy(() =>
  import("@uiw/react-codemirror").then((m) => ({ default: m.default })),
);
const loadExtensions = async (schema: CodePlotSchema | null) => {
  const [pyMod, acMod, viewMod, stateMod] = await Promise.all([
    import("@codemirror/lang-python"),
    import("@codemirror/autocomplete"),
    import("@codemirror/view"),
    import("@codemirror/state"),
  ]);
  const py = pyMod.python();
  const ac = acMod.autocompletion({
    override: [makeCompletionSource(schema)],
  });
  // Tab behavior:
  //   • popup open  → accept the highlighted completion
  //   • cursor right after an identifier char / `.` / `"` / `'` / `[`
  //                 → open completion
  //   • everywhere else → return false to fall through to the default
  //                       indent handler. Prec.highest only so we get
  //                       FIRST CRACK at Tab, not so we steal it.
  const tabKey = stateMod.Prec.highest(
    viewMod.keymap.of([{
      key: "Tab",
      run: (view) => {
        if (acMod.completionStatus(view.state) === "active") {
          return acMod.acceptCompletion(view);
        }
        const pos = view.state.selection.main.head;
        const before = pos > 0 ? view.state.sliceDoc(pos - 1, pos) : "";
        if (/[\w."'[]/.test(before)) {
          return acMod.startCompletion(view);
        }
        return false;
      },
    }]),
  );
  return [py, ac, tabKey];
};

interface CodePlotSchema {
  df_columns: string[];
  array_observables: string[];
  n_runs: number;
  runs: { uuid: string; sweep_uuid: string; params: Record<string, unknown> }[];
}

/** Build a scannable dropdown label for a per-run pick.
 *  "alpha=0.5 seed=1 · run-3a7…"  — params join compact, uuid suffix as the
 *  unique tail-breaker for runs that share params. Falls back to uuid head
 *  alone when a run carries no params. */
function formatRunLabel(r: { uuid: string; params: Record<string, unknown> }): string {
  const head = r.uuid.replace(/^run-/, "").slice(0, 8);
  const entries = Object.entries(r.params)
    .map(([k, v]) => `${k}=${fmtVal(v)}`)
    .join(" ");
  return entries ? `${entries} · ${head}…` : `run-${head}…`;
}

function fmtVal(v: unknown): string {
  if (typeof v === "number") {
    // Drop trailing zeros on floats; integers stay bare. Cap at 6 sig figs.
    return Number.isInteger(v) ? String(v) : Number(v.toPrecision(6)).toString();
  }
  if (typeof v === "boolean") return v ? "T" : "F";
  return String(v);
}

/** CodeMirror completion source. Two routes:
 *
 *  1. String-literal contexts — `df["…"]` and `load_array("…")` — short-
 *     circuit to the live schema synchronously. Jedi can't introspect the
 *     contents of runtime string keys.
 *  2. Everything else — `df.`, `ax.`, `df.groupby("X").agg(...).`, etc. —
 *     ships the buffer to the server's jedi endpoint, which prepends a
 *     prelude that types `df` as a real DataFrame with the live column set.
 *
 *  In-flight requests are aborted whenever a new completion fires, so rapid
 *  typing doesn't pile up stale responses. */
function makeCompletionSource(schema: CodePlotSchema | null) {
  let inflight: AbortController | null = null;

  return async (
    ctx: import("@codemirror/autocomplete").CompletionContext,
  ): Promise<import("@codemirror/autocomplete").CompletionResult | null> => {
    const cols = schema?.df_columns ?? [];
    const arrayObs = schema?.array_observables ?? [];

    // df[…   /  df[[…   — no opening quote yet. Suggest quoted column
    // names so accepting `Re` inserts `"Re"`. Covers the "I typed `df[`
    // and want to see what columns exist" path.
    const bareBracket = ctx.matchBefore(/df\[\[?\s*(?:["'][^"']*["']\s*,\s*)*(\w*)$/);
    if (bareBracket) {
      const tail = bareBracket.text.match(/(\w*)$/)![1];
      return {
        from: bareBracket.to - tail.length,
        options: cols.map((c) => ({
          label:  c,
          type:   "property",
          apply:  `"${c}"`,
        })),
        validFor: /^\w*$/,
      };
    }

    // df["…"] / df['…'] — single column. Also df[["a", "b", "…"]] — list
    // of columns; the optional second `[` and the (quoted-comma-)* prefix
    // cover already-typed entries.
    const bracket = ctx.matchBefore(
      /df\[\[?\s*(?:["'][^"']*["']\s*,\s*)*["'][^"']*$/,
    );
    if (bracket) {
      const quoteIdx = Math.max(
        bracket.text.lastIndexOf('"'),
        bracket.text.lastIndexOf("'"),
      );
      return {
        from: bracket.from + quoteIdx + 1,
        options: cols.map((c) => ({ label: c, type: "property" })),
        validFor: /^[^"'\]]*$/,
      };
    }

    // load_array("…") — array observable names.
    const la = ctx.matchBefore(/load_array\(\s*["'][^"']*$/);
    if (la) {
      const quoteIdx = Math.max(
        la.text.lastIndexOf('"'),
        la.text.lastIndexOf("'"),
      );
      return {
        from: la.from + quoteIdx + 1,
        options: arrayObs.map((c) => ({ label: c, type: "property" })),
        validFor: /^[^"'\)]*$/,
      };
    }

    // Everything else → jedi. Trigger when there's a word char before the
    // cursor, when we're sitting right after a `.`, or on explicit invoke.
    const word = ctx.matchBefore(/\w*$/);
    const before = ctx.state.sliceDoc(Math.max(0, ctx.pos - 1), ctx.pos);
    if (!ctx.explicit && !word?.text && before !== ".") return null;

    const lineInfo = ctx.state.doc.lineAt(ctx.pos);
    const line = lineInfo.number;
    const column = ctx.pos - lineInfo.from;

    inflight?.abort();
    inflight = new AbortController();
    const signal = inflight.signal;
    let result;
    try {
      result = await api.codePlotComplete({
        source: ctx.state.doc.toString(),
        line,
        column,
        df_columns: cols,
        array_observables: arrayObs,
      }, signal);
    } catch {
      return null;   // aborted or network error — let CM keep typing
    }
    if (signal.aborted) return null;

    return {
      from: word?.from ?? ctx.pos,
      options: result.completions.map((c) => ({
        label:  c.label,
        type:   c.type,
        detail: c.detail ?? undefined,
      })),
      validFor: /^\w*$/,
    };
  };
}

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
  /** 'sweep' = script operates on the full df (default).
   *  'per_run' = script operates on one run at a time; the preview shows
   *  a chosen run, and 'Promote' attaches the rendered images as an
   *  image observable on a sweep. */
  scope?: "sweep" | "per_run";
  onScopeChange?: (scope: "sweep" | "per_run") => void;
  /** Called when the user clicks Save. The parent persists to DB. */
  onSave: (source: string) => Promise<void>;
}

/** Starter snippet for per-run scope. df has ONE row; arrays are 1-stacks. */
const STARTER_PER_RUN = `# Per-run scope. df has exactly ONE row (this run); arrays are 1-element
# stacks. The PNG you render here becomes the run's per-run image
# observable when you promote.
row = df.iloc[0]
xs = load_array("result.x_trace")[0]
ys = load_array("result.y_trace")[0]
ax.plot(xs, ys, lw=0.4)
ax.set_title(f"{row.sweep_name} · {row.run_uuid[:12]}")
ax.set_xlabel("x"); ax.set_ylabel("y")
`;

/** Default snippet for a fresh code_plot. Aims to render *something* even
 *  on an empty catalogue — the fallback path drops a "available columns"
 *  text annotation so the user immediately sees what `df` contains. */
const STARTER_SNIPPET = `# df: one row per run in scope. Columns:
#   run_uuid, status, sweep_uuid, sweep_name, bookmarked, is_stale,
#   started_at, completed_at, notes, plus every parameter and scalar
#   observable flattened (e.g. parameter "alpha", scalar "result.energy").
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
  uuid, initialSource, sweepUuids, layout = "card",
  scope = "sweep", onScopeChange,
  onSave,
}: CodePlotProps) {
  const [source, setSource] = useState(
    initialSource || (scope === "per_run" ? STARTER_PER_RUN : STARTER_SNIPPET),
  );
  const [previewRunUuid, setPreviewRunUuid] = useState<string | null>(null);
  const [imgUrl, setImgUrl] = useState<string | null>(null);
  const [stdout, setStdout] = useState<string>("");
  const [err, setErr] = useState<CodePlotError | null>(null);
  const [dirty, setDirty] = useState(false);
  const lastUrlRef = useRef<string | null>(null);
  const [extensions, setExtensions] = useState<unknown[] | null>(null);

  const schemaQ = useQuery({
    queryKey: ["named-plots", uuid, "schema"] as const,
    queryFn: () => api.codePlotSchema(uuid),
  });
  const schema = schemaQ.data ?? null;

  // When scope flips to per_run (or the schema first loads), default the
  // preview run to the first one in scope.
  useEffect(() => {
    if (scope !== "per_run") return;
    const uuids = schema?.runs.map((r) => r.uuid) ?? [];
    if (previewRunUuid && uuids.includes(previewRunUuid)) return;
    setPreviewRunUuid(uuids[0] ?? null);
  }, [scope, schema, previewRunUuid]);

  // Re-build extensions whenever the schema changes so the completion
  // source captures the latest column set.
  useEffect(() => {
    loadExtensions(schema).then(setExtensions);
  }, [schema]);
  const extReady = extensions !== null;

  // Stable list reference for CodeMirror (avoids re-mounting the editor
  // when an unrelated state changes).
  const extensionsArr = useMemo(() => extensions ?? [], [extensions]);

  useEffect(() => {
    return () => {
      if (lastUrlRef.current) URL.revokeObjectURL(lastUrlRef.current);
    };
  }, []);

  const runMutation = useMutation({
    mutationFn: () =>
      api.renderCodePlotPreview(uuid, {
        source,
        sweep_uuids: sweepUuids,
        run_uuid: scope === "per_run" ? previewRunUuid : null,
      }),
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
        <header className="flex items-center gap-2 px-3 py-1.5 border-b border-rule bg-paper-2/40 mono text-[10.5px] uppercase tracking-wider text-ink-soft flex-wrap">
          <span>source</span>
          {onScopeChange ? (
            <ScopeToggle scope={scope} onChange={onScopeChange} />
          ) : (
            <span className="text-ink-fade/70 normal-case">{scope === "per_run" ? "per-run" : "sweep"}</span>
          )}
          {scope === "per_run" && schema && schema.runs.length > 0 && (
            <select
              value={previewRunUuid ?? ""}
              onChange={(e) => setPreviewRunUuid(e.target.value || null)}
              className="bg-paper border border-rule text-ink mono text-[11px] normal-case px-1 py-0.5 max-w-[260px]"
              title="Run shown in the preview"
            >
              {schema.runs.map((r) => (
                <option key={r.uuid} value={r.uuid}>
                  {formatRunLabel(r)}
                </option>
              ))}
            </select>
          )}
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
          {scope === "per_run" && schema && schema.runs.length > 0 && (
            <PromoteButton
              uuid={uuid}
              source={source}
              dirty={dirty}
              schema={schema}
              sweepUuids={sweepUuids}
            />
          )}
        </header>
        <div className={cn("min-h-0 overflow-auto", editorHeight)}>
          <Suspense
            fallback={
              <div className="mono text-[11.5px] text-ink-fade p-3">
                loading editor…
              </div>
            }
          >
            {extReady ? (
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
                  // CodeMirror's built-in autocompletion is replaced by our
                  // schema-aware extension; disable the default trigger so
                  // we don't double-fire.
                  autocompletion: false,
                }}
                extensions={extensionsArr as never[]}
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


// ─── Scope toggle ───────────────────────────────────────────────────────────

function ScopeToggle({
  scope, onChange,
}: {
  scope: "sweep" | "per_run";
  onChange: (next: "sweep" | "per_run") => void;
}) {
  return (
    <div className="inline-flex border border-rule normal-case" role="group">
      {(["sweep", "per_run"] as const).map((s, i) => (
        <button
          key={s}
          onClick={() => onChange(s)}
          className={cn(
            "mono text-[10.5px] px-1.5 h-[20px] leading-none",
            i > 0 && "border-l border-rule",
            scope === s
              ? "bg-paper-2 text-ink"
              : "text-ink-fade hover:text-ink",
          )}
          title={s === "per_run"
            ? "Script renders ONE figure per run; promote to attach as an image observable"
            : "Script renders ONE figure across all runs in scope"}
        >
          {s === "per_run" ? "per-run" : "sweep"}
        </button>
      ))}
    </div>
  );
}


// ─── Promote button ─────────────────────────────────────────────────────────

function PromoteButton({
  uuid, source, dirty, schema, sweepUuids,
}: {
  uuid: string;
  source: string;
  dirty: boolean;
  schema: {
    runs: { uuid: string; sweep_uuid: string }[];
  };
  sweepUuids: string[] | null;
}) {
  const qc = useQueryClient();
  // Promote attaches to a single sweep. Pick the first sweep visible in
  // scope (the typical per-run case is single-sweep curation).
  const targetSweep = useMemo(() => {
    if (sweepUuids && sweepUuids.length === 1) return sweepUuids[0];
    // From the runs list pick the first unique sweep.
    const set = new Set(schema.runs.map((r) => r.sweep_uuid).filter(Boolean));
    return [...set][0] ?? null;
  }, [sweepUuids, schema]);
  const [busy, setBusy] = useState(false);
  const dialog = useDialog();

  const onClick = async () => {
    if (!targetSweep) {
      await dialog.alert("Pick a single sweep in the scope before promoting.",
                         { tone: "warn" });
      return;
    }
    if (dirty && !await dialog.confirm(
      "Unsaved edits — promote uses the LAST SAVED source. Continue anyway?",
      { tone: "warn", okLabel: "Promote" }
    )) {
      return;
    }
    const name = await dialog.prompt(
      "Name the per-run image observable:",
      { placeholder: "result.snapshot" },
    );
    if (!name) return;
    setBusy(true);
    try {
      const result = await api.promoteCodePlot(uuid, {
        sweep_uuid: targetSweep,
        observable_name: name,
        description: "Promoted from per-run code_plot",
      });
      await dialog.alert(
        `Promoted to ${result.observable_name} — `
        + `${result.rendered} rendered, ${result.failed} failed.`,
      );
      qc.invalidateQueries({ queryKey: ["sweep"] });
    } catch (e) {
      await dialog.alert(`Promote failed: ${e}`, { tone: "danger" });
    } finally {
      setBusy(false);
    }
    // Suppress lint on unused source — kept in scope so future refactors
    // can show a confirmation diff.
    void source;
  };

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || !targetSweep}
      className={cn(
        "mono text-[10.5px] uppercase tracking-wider border border-accent px-2 h-6 leading-none transition-colors",
        busy || !targetSweep
          ? "text-ink-fade border-rule cursor-not-allowed"
          : "text-accent hover:bg-accent hover:text-paper",
      )}
      title="Render the script for every run in scope and attach as an image observable"
    >
      {busy ? "promoting…" : "promote ↗"}
    </button>
  );
}
