import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const CodeMirror = lazy(() =>
  import("@uiw/react-codemirror").then((m) => ({ default: m.default })),
);
const loadExtensions = async (schema: CodePlotSchema | null) => {
  const [pyMod, acMod] = await Promise.all([
    import("@codemirror/lang-python"),
    import("@codemirror/autocomplete"),
  ]);
  const py = pyMod.python();
  const ac = acMod.autocompletion({
    override: [makeCompletionSource(schema, acMod)],
  });
  return [py, ac];
};

interface CodePlotSchema {
  df_columns: string[];
  array_observables: string[];
  n_runs: number;
}

/** CodeMirror completion source feeding three classes of suggestion:
 *  1. Bare locals — df, plt, sns, np, pd, ax, fig, load_array — anywhere.
 *  2. df.<col> and df["col"] — completes against the live df schema.
 *  3. load_array("…") — completes against the array observable list. */
function makeCompletionSource(
  schema: CodePlotSchema | null,
  acMod: typeof import("@codemirror/autocomplete"),
) {
  // Curated method/attribute lists per known object. Static, not type-aware
  // — but good enough to keep `df.`, `ax.`, `plt.`, `np.`, `sns.`, `pd.`
  // from feeling like dead ends. Real pyright-level completion would need
  // jedi running server-side; this is the ~80%-value bridge.
  const DF_METHODS = [
    "head","tail","describe","info","shape","columns","index","dtypes","empty","size",
    "iloc","loc","at","iat",
    "sort_values","sort_index","groupby","query","filter","where","mask",
    "dropna","fillna","isna","notna","duplicated","drop_duplicates","drop","rename",
    "assign","apply","applymap","map","pipe","transform","agg","aggregate",
    "merge","join","concat","append","sample","reset_index","set_index",
    "to_numpy","to_dict","to_csv","to_parquet","to_json",
    "select_dtypes","astype","copy","memory_usage",
    "mean","median","sum","std","var","min","max","quantile","corr","cov","count",
    "plot","hist","value_counts","unique","nunique",
  ];
  const SERIES_METHODS = [
    "head","tail","describe","unique","nunique","value_counts","isna","notna",
    "dropna","fillna","astype","map","apply","sort_values","sort_index",
    "mean","median","std","var","sum","min","max","quantile","argmin","argmax",
    "abs","cumsum","cumprod","cummax","cummin","diff","pct_change","shift",
    "rolling","expanding","ewm","resample",
    "to_numpy","to_list","name","dtype","values","index",
  ];
  const AX_METHODS = [
    "plot","scatter","bar","barh","hist","hist2d","hexbin","fill_between","fill_betweenx",
    "errorbar","step","stem","quiver","contour","contourf","imshow","pcolormesh",
    "axhline","axvline","axhspan","axvspan","axline","text","annotate","arrow",
    "set_xlabel","set_ylabel","set_title","set_xlim","set_ylim","set_xscale","set_yscale",
    "set_xticks","set_yticks","set_xticklabels","set_yticklabels","set_aspect","set_axis_off",
    "legend","grid","tick_params","minorticks_on","minorticks_off","invert_xaxis","invert_yaxis",
    "twinx","twiny","get_xlim","get_ylim","get_xticks","get_yticks",
    "add_patch","add_line","add_collection","add_artist","spines","transAxes",
  ];
  const PLT_FUNCS = [
    "subplots","figure","subplot","subplots_adjust","tight_layout","close","show","savefig",
    "axes","gca","gcf","sca","clf","cla",
    "plot","scatter","hist","bar","barh","contour","contourf","imshow","pcolormesh",
    "xlabel","ylabel","title","xlim","ylim","xscale","yscale","xticks","yticks",
    "legend","grid","colorbar","tight_layout","setp","getp",
    "cm","colormaps","rcParams","style",
  ];
  const NP_FUNCS = [
    "array","asarray","zeros","ones","empty","full","arange","linspace","geomspace","logspace",
    "meshgrid","mgrid","ogrid","random","stack","vstack","hstack","concatenate","split","tile",
    "mean","median","std","var","sum","min","max","argmin","argmax","cumsum","cumprod","diff",
    "abs","sign","sqrt","exp","log","log2","log10","sin","cos","tan","arcsin","arccos","arctan","arctan2",
    "clip","round","floor","ceil","unique","nonzero","where","isnan","isinf","isfinite",
    "dot","matmul","cross","linalg","fft","interp","gradient","trapz","percentile","quantile",
    "histogram","histogram2d","corrcoef","cov","ndarray","float64","int64","bool_","nan","inf","pi","e",
  ];
  const SNS_FUNCS = [
    "scatterplot","lineplot","relplot","regplot","lmplot","residplot",
    "histplot","kdeplot","ecdfplot","rugplot","jointplot","pairplot","displot",
    "boxplot","violinplot","stripplot","swarmplot","barplot","countplot","pointplot","catplot",
    "heatmap","clustermap","FacetGrid","PairGrid","JointGrid",
    "set_theme","set_style","set_palette","color_palette","despine","move_legend",
  ];
  const PD_FUNCS = [
    "DataFrame","Series","Index","read_csv","read_parquet","read_json","read_pickle",
    "concat","merge","cut","qcut","date_range","to_datetime","to_numeric","isna","notna",
    "Categorical","Timestamp","Timedelta","DateOffset","options","NA","NaT",
  ];

  // Helper: turn a string list into CompletionResult options of `type`.
  const opts = (
    items: string[], type = "method", detail?: string,
  ) => items.map((label) => ({ label, type, ...(detail ? { detail } : {}) }));

  const LOCALS = [
    { label: "df",         type: "variable", detail: "DataFrame of runs in scope" },
    { label: "fig",        type: "variable", detail: "matplotlib Figure" },
    { label: "ax",         type: "variable", detail: "matplotlib Axes" },
    { label: "plt",        type: "namespace", detail: "matplotlib.pyplot" },
    { label: "sns",        type: "namespace", detail: "seaborn" },
    { label: "np",         type: "namespace", detail: "numpy" },
    { label: "pd",         type: "namespace", detail: "pandas" },
    { label: "load_array", type: "function", detail: "(name) → (n_runs, T) ndarray" },
  ];

  return (ctx: import("@codemirror/autocomplete").CompletionContext) => {
    const cols = schema?.df_columns ?? [];
    const arrayObs = schema?.array_observables ?? [];

    // df["…"] or df['…']  — bracket access
    const bracket = ctx.matchBefore(/df\[\s*["'][^"']*$/);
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

    // df["X"].method — column-as-Series → suggest Series methods
    const seriesDot = ctx.matchBefore(/df\[\s*["'][^"']+["']\s*\]\.\w*$/);
    if (seriesDot) {
      const lastDot = seriesDot.text.lastIndexOf(".");
      return {
        from: seriesDot.from + lastDot + 1,
        options: opts(SERIES_METHODS, "method", "Series"),
        validFor: /^\w*$/,
      };
    }

    // df.X — attribute access. Mix columns + DataFrame methods so both
    // df.L and df.sort_values land. Columns first for the demo workflow.
    const dot = ctx.matchBefore(/df\.\w*$/);
    if (dot) {
      const dotIdx = dot.text.indexOf(".");
      return {
        from: dot.from + dotIdx + 1,
        options: [
          ...cols.map((c) => ({ label: c, type: "property", detail: "column" })),
          ...opts(DF_METHODS, "method", "DataFrame"),
        ],
        validFor: /^\w*$/,
      };
    }

    // ax.X / fig.X / plt.X / np.X / sns.X / pd.X — namespace dot access.
    for (const [name, list, detail] of [
      ["ax",  AX_METHODS,  "Axes"],
      ["fig", AX_METHODS,  "Figure"],          // overlap is good-enough
      ["plt", PLT_FUNCS,   "pyplot"],
      ["np",  NP_FUNCS,    "numpy"],
      ["sns", SNS_FUNCS,   "seaborn"],
      ["pd",  PD_FUNCS,    "pandas"],
    ] as const) {
      const re = new RegExp(`\\b${name}\\.\\w*$`);
      const m = ctx.matchBefore(re);
      if (m) {
        const lastDot = m.text.lastIndexOf(".");
        return {
          from: m.from + lastDot + 1,
          options: opts(list, "method", detail),
          validFor: /^\w*$/,
        };
      }
    }

    // load_array("…")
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

    // Bare identifier — propose locals + columns + array obs.
    const word = ctx.matchBefore(/\w+/);
    if (!word && !ctx.explicit) return null;
    return {
      from: word ? word.from : ctx.pos,
      options: [
        ...LOCALS,
        ...cols.map((c) => ({ label: `df["${c}"]`, type: "property",
                              detail: "df column" })),
      ],
      validFor: /^\w*$/,
    };
    // unused: acMod (kept for type-import side effect on the function param)
    void acMod;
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
    if (previewRunUuid && schema?.run_uuids.includes(previewRunUuid)) return;
    setPreviewRunUuid(schema?.run_uuids?.[0] ?? null);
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
          {scope === "per_run" && schema && schema.run_uuids.length > 0 && (
            <select
              value={previewRunUuid ?? ""}
              onChange={(e) => setPreviewRunUuid(e.target.value || null)}
              className="bg-paper border border-rule text-ink mono text-[11px] normal-case px-1 py-0.5 max-w-[180px]"
              title="Run shown in the preview"
            >
              {schema.run_uuids.map((ru) => (
                <option key={ru} value={ru}>{ru.slice(0, 18)}…</option>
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
          {scope === "per_run" && schema && schema.run_uuids.length > 0 && (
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
    run_uuids: string[];
    sweep_uuid_by_run: Record<string, string>;
  };
  sweepUuids: string[] | null;
}) {
  const qc = useQueryClient();
  // Promote attaches to a single sweep. Pick the first sweep visible in
  // scope (the typical per-run case is single-sweep curation).
  const targetSweep = useMemo(() => {
    if (sweepUuids && sweepUuids.length === 1) return sweepUuids[0];
    // From schema's sweep_uuid_by_run pick the first unique sweep.
    const set = new Set(Object.values(schema.sweep_uuid_by_run));
    return [...set][0] ?? null;
  }, [sweepUuids, schema]);
  const [busy, setBusy] = useState(false);

  const onClick = async () => {
    if (!targetSweep) {
      window.alert("Pick a single sweep in the scope before promoting.");
      return;
    }
    if (dirty &&
        !window.confirm("Unsaved edits — promote uses the LAST SAVED source. Continue anyway?")) {
      return;
    }
    const name = window.prompt(
      "Name the per-run image observable:",
      "result.attractor",
    );
    if (!name) return;
    setBusy(true);
    try {
      const result = await api.promoteCodePlot(uuid, {
        sweep_uuid: targetSweep,
        observable_name: name,
        description: "Promoted from per-run code_plot",
      });
      window.alert(
        `Promoted to ${result.observable_name} — `
        + `${result.rendered} rendered, ${result.failed} failed.`,
      );
      qc.invalidateQueries({ queryKey: ["sweep"] });
    } catch (e) {
      window.alert(`Promote failed: ${e}`);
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
