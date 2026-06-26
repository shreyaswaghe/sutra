import {
  createContext, useCallback, useContext, useEffect, useMemo,
  useRef, useState, type ReactNode,
} from "react";
import { cn } from "@/lib/utils";

/** Drop-in replacement for window.alert / .confirm / .prompt that renders
 *  a Sutra-styled modal instead of the browser's native dialog. Mount the
 *  provider once at the app root; call useDialog() from any descendant. */

type AlertOptions   = { tone?: "info" | "warn" | "danger" };
type ConfirmOptions = { tone?: "info" | "warn" | "danger"; okLabel?: string; cancelLabel?: string };
type PromptOptions  = { default?: string; placeholder?: string; okLabel?: string };

interface DialogApi {
  alert:   (message: string, opts?: AlertOptions)   => Promise<void>;
  confirm: (message: string, opts?: ConfirmOptions) => Promise<boolean>;
  prompt:  (message: string, opts?: PromptOptions)  => Promise<string | null>;
}

const Ctx = createContext<DialogApi | null>(null);

type DialogState =
  | { kind: "alert";   message: string; tone: "info" | "warn" | "danger";
      resolve: () => void }
  | { kind: "confirm"; message: string; tone: "info" | "warn" | "danger";
      okLabel: string; cancelLabel: string;
      resolve: (ok: boolean) => void }
  | { kind: "prompt";  message: string;
      defaultValue: string; placeholder: string; okLabel: string;
      resolve: (value: string | null) => void };

export function DialogProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<DialogState | null>(null);

  // Stable API ref so consumers' useEffect deps stay simple.
  const api = useMemo<DialogApi>(() => ({
    alert: (message, opts = {}) =>
      new Promise<void>((resolve) =>
        setState({
          kind: "alert", message,
          tone: opts.tone ?? "info",
          resolve,
        })),
    confirm: (message, opts = {}) =>
      new Promise<boolean>((resolve) =>
        setState({
          kind: "confirm", message,
          tone:        opts.tone ?? "warn",
          okLabel:     opts.okLabel     ?? "OK",
          cancelLabel: opts.cancelLabel ?? "Cancel",
          resolve,
        })),
    prompt: (message, opts = {}) =>
      new Promise<string | null>((resolve) =>
        setState({
          kind: "prompt", message,
          defaultValue: opts.default     ?? "",
          placeholder:  opts.placeholder ?? "",
          okLabel:      opts.okLabel     ?? "OK",
          resolve,
        })),
  }), []);

  const handleConfirm = useCallback((value: string | boolean | undefined) => {
    if (!state) return;
    setState(null);
    if (state.kind === "alert")   (state.resolve as () => void)();
    if (state.kind === "confirm") (state.resolve as (ok: boolean) => void)(value === true);
    if (state.kind === "prompt")  (state.resolve as (v: string | null) => void)(typeof value === "string" ? value : null);
  }, [state]);

  const handleCancel = useCallback(() => {
    if (!state) return;
    setState(null);
    if (state.kind === "alert")   (state.resolve as () => void)();
    if (state.kind === "confirm") (state.resolve as (ok: boolean) => void)(false);
    if (state.kind === "prompt")  (state.resolve as (v: string | null) => void)(null);
  }, [state]);

  return (
    <Ctx.Provider value={api}>
      {children}
      {state && <Modal state={state} onOk={handleConfirm} onCancel={handleCancel} />}
    </Ctx.Provider>
  );
}

export function useDialog(): DialogApi {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useDialog must be inside <DialogProvider>");
  return ctx;
}

// ── Modal ─────────────────────────────────────────────────────────────────

function Modal({
  state, onOk, onCancel,
}: {
  state: DialogState;
  onOk:     (value: string | boolean | undefined) => void;
  onCancel: () => void;
}) {
  const [value, setValue] = useState(
    state.kind === "prompt" ? state.defaultValue : "",
  );
  const inputRef = useRef<HTMLInputElement>(null);

  // Reset value + focus the appropriate control whenever a new dialog opens.
  useEffect(() => {
    if (state.kind === "prompt") {
      setValue(state.defaultValue);
      requestAnimationFrame(() => {
        const el = inputRef.current;
        if (el) { el.focus(); el.select(); }
      });
    }
  }, [state]);

  // Global key handling — Enter accepts, Esc dismisses.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onCancel();
        return;
      }
      if (e.key === "Enter") {
        // For prompt, Enter inside the input fires the form submit handler
        // below — skip the global path so we don't double-fire.
        if (state.kind === "prompt") return;
        e.preventDefault();
        onOk(state.kind === "alert" ? undefined : true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state, onOk, onCancel]);

  const tone = "tone" in state ? state.tone : "info";
  const accentClass = tone === "danger"
    ? "text-accent border-accent"
    : tone === "warn"
      ? "text-accent border-accent"
      : "text-ink border-ink-soft";

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-[70] bg-ink/40 backdrop-blur-sm flex items-center justify-center px-4"
      onClick={onCancel}
    >
      <div
        className="bg-paper border border-rule shadow-2xl w-full max-w-[480px]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 border-b border-rule">
          <div className="eyebrow text-ink-fade mb-1.5">
            {state.kind === "alert"   ? "Notice"
             : state.kind === "confirm" ? "Confirm"
             : "Input"}
          </div>
          <div className="text-[13.5px] text-ink whitespace-pre-wrap leading-snug">
            {state.message}
          </div>
        </div>

        {state.kind === "prompt" && (
          <form
            className="px-5 py-3 border-b border-rule"
            onSubmit={(e) => {
              e.preventDefault();
              onOk(value);
            }}
          >
            <input
              ref={inputRef}
              type="text"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder={state.placeholder}
              className="w-full px-3 py-1.5 bg-paper-2 border border-rule text-ink placeholder:text-ink-fade outline-none focus:border-ink-soft mono text-[13px]"
            />
          </form>
        )}

        <div className="px-5 py-3 flex items-center justify-end gap-2">
          {state.kind !== "alert" && (
            <button
              type="button"
              onClick={onCancel}
              className="mono text-[11px] uppercase tracking-wider border border-rule text-ink-soft hover:text-ink hover:border-ink-soft px-2.5 h-7 inline-flex items-center transition-colors"
            >
              {state.kind === "confirm" ? state.cancelLabel : "Cancel"}
            </button>
          )}
          <button
            type="button"
            autoFocus={state.kind !== "prompt"}
            onClick={() => onOk(state.kind === "prompt"
              ? value
              : state.kind === "confirm" ? true : undefined)}
            className={cn(
              "mono text-[11px] uppercase tracking-wider border px-2.5 h-7 inline-flex items-center transition-colors",
              accentClass,
              "hover:bg-ink hover:text-paper",
            )}
          >
            {state.kind === "confirm" ? state.okLabel
             : state.kind === "prompt"  ? state.okLabel
             : "OK"}
          </button>
        </div>
      </div>
    </div>
  );
}
