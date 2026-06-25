import { useNavigate, useRouterState } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { streamChat, type UiAction } from "@/lib/chatStream";
import { broadcastInvalidate } from "@/lib/broadcast";
import { cn } from "@/lib/utils";

/**
 * Side-drawer LLM chat panel.
 *
 * - State is local to the panel (Sutra has no chat history persistence yet).
 * - Auto-detects sweep/run context from the current route so the agent gets
 *   a [Context: ...] prefix and skips redundant lookups.
 * - Streams the assistant's response token-by-token; renders tool_call /
 *   tool_result / ui_action frames as inline cards.
 * - ui_action effects are applied client-side here (navigate, invalidate
 *   React Query, set sweep-page filter, etc.) rather than going through a
 *   full reload.
 */

type ToolEffect = {
  id: string;
  name: string;
  args: Record<string, unknown>;
  result?: string;
  action?: UiAction;
  /** True after the user clicked "undo" — disables the button + crosses out. */
  undone?: boolean;
  /** True while the undo is in-flight. */
  undoing?: boolean;
};

interface Msg {
  role: "user" | "assistant";
  content: string;
  effects?: ToolEffect[];
}

export function ChatPanel({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const ctx = routeContext(pathname);

  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollerRef = useRef<HTMLDivElement | null>(null);

  // Keep the transcript pinned to the bottom while streaming.
  useEffect(() => {
    const el = scrollerRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs]);

  // Esc closes the panel.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const goTo = useCallback((to: string) => {
    // Use TanStack navigate so the chat panel state survives; fall back to
    // a hard reload only if the router rejects (e.g. an unrecognised path).
    try {
      navigate({ to: to as never, replace: false });
    } catch {
      window.location.assign(to);
    }
  }, [navigate]);

  const applyUiAction = useCallback(
    (action: UiAction) => {
      switch (action.kind) {
        case "navigate":
          goTo(action.to);
          break;
        case "invalidate":
          for (const key of action.query_keys) {
            qc.invalidateQueries({ queryKey: key });
          }
          // Other open tabs need to know too — they're looking at the same
          // catalogue and probably have the same plot/sweep cached.
          broadcastInvalidate(action.query_keys);
          if (action.navigate_to) goTo(action.navigate_to);
          break;
        case "set_filter":
          // Forward to the sweep page via a custom event the page listens for.
          window.dispatchEvent(new CustomEvent("sutra:set-filter", {
            detail: { filter: action.filter },
          }));
          break;
        case "select_runs":
          window.dispatchEvent(new CustomEvent("sutra:select-runs", {
            detail: { run_uuids: action.run_uuids },
          }));
          break;
        case "toast":
          // Plain toast for now; replace with a stylable component later.
          console[action.level === "warn" ? "warn" : "log"](
            `[sutra] ${action.message}`,
          );
          break;
      }
    },
    [qc, goTo],
  );

  const send = useCallback(async () => {
    const text = input.trim();
    if (!text || pending) return;
    const userMsg: Msg = { role: "user", content: text };
    const assistantMsg: Msg = { role: "assistant", content: "", effects: [] };

    setMsgs((prev) => [...prev, userMsg, assistantMsg]);
    setInput("");
    setPending(true);
    abortRef.current = new AbortController();

    // Build the message history the API expects (only role+content).
    const history = [...msgs, userMsg].map((m) => ({
      role: m.role,
      content: m.content,
    }));

    try {
      for await (const frame of streamChat(
        {
          messages:    history,
          sweep_uuid:  ctx.sweepUuid ?? null,
          run_uuid:    ctx.runUuid ?? null,
        },
        abortRef.current.signal,
      )) {
        if (frame.type === "token") {
          setMsgs((prev) => {
            const last = prev[prev.length - 1];
            return [
              ...prev.slice(0, -1),
              { ...last, content: last.content + frame.content },
            ];
          });
        } else if (frame.type === "tool_call") {
          const effect: ToolEffect = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
            name: frame.name,
            args: frame.args,
          };
          setMsgs((prev) => {
            const last = prev[prev.length - 1];
            return [
              ...prev.slice(0, -1),
              { ...last, effects: [...(last.effects ?? []), effect] },
            ];
          });
        } else if (frame.type === "tool_result") {
          setMsgs((prev) => {
            const last = prev[prev.length - 1];
            // Fill in the most recent matching effect that hasn't been
            // resolved — the same tool may be called twice in one turn.
            const effects = [...(last.effects ?? [])];
            for (let i = effects.length - 1; i >= 0; i--) {
              if (effects[i].name === frame.name && effects[i].result === undefined) {
                effects[i] = { ...effects[i], result: frame.content };
                break;
              }
            }
            return [...prev.slice(0, -1), { ...last, effects }];
          });
        } else if (frame.type === "ui_action") {
          setMsgs((prev) => {
            const last = prev[prev.length - 1];
            const effects = [...(last.effects ?? [])];
            for (let i = effects.length - 1; i >= 0; i--) {
              if (effects[i].name === frame.name && effects[i].action === undefined) {
                effects[i] = { ...effects[i], action: frame.action };
                break;
              }
            }
            return [...prev.slice(0, -1), { ...last, effects }];
          });
          applyUiAction(frame.action);
        } else if (frame.type === "error") {
          setMsgs((prev) => {
            const last = prev[prev.length - 1];
            return [
              ...prev.slice(0, -1),
              {
                ...last,
                content:
                  (last.content ? last.content + "\n\n" : "") +
                  `⚠️ ${frame.content}`,
              },
            ];
          });
        }
        // 'done' is implicit — the stream ends.
      }
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) {
        setMsgs((prev) => {
          const last = prev[prev.length - 1];
          return [
            ...prev.slice(0, -1),
            { ...last, content: last.content + `\n\n⚠️ ${e}` },
          ];
        });
      }
    } finally {
      setPending(false);
      abortRef.current = null;
    }
  }, [input, pending, msgs, ctx.sweepUuid, ctx.runUuid, applyUiAction]);

  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  // Undo: replay the saved undo descriptor through /api/llm/tool, then mark
  // the originating effect as undone in the transcript.
  const undoEffect = useCallback(
    async (effectId: string) => {
      // Snapshot before-state to find which msg holds this effect.
      let targetUndo: { tool: string; args: Record<string, unknown> } | null = null;
      setMsgs((prev) => prev.map((m) => ({
        ...m,
        effects: m.effects?.map((e) => {
          if (e.id !== effectId || !e.action) return e;
          const a = e.action;
          if (!("undo" in a) || !a.undo) return e;
          targetUndo = a.undo;
          return { ...e, undoing: true };
        }),
      })));
      if (!targetUndo) return;
      // TS: targetUndo is narrowed to non-null above; assignment inside the
      // setMsgs callback masks the narrowing, so re-assert.
      const undo = targetUndo as { tool: string; args: Record<string, unknown> };
      try {
        const r = await fetch("/api/llm/tool", {
          method:  "POST",
          headers: { "content-type": "application/json" },
          body:    JSON.stringify({ name: undo.tool, args: undo.args }),
        });
        if (r.ok) {
          const { action } = await r.json() as { action: UiAction | null };
          if (action) applyUiAction(action);
        }
      } catch (e) {
        console.warn("undo failed:", e);
      } finally {
        setMsgs((prev) => prev.map((m) => ({
          ...m,
          effects: m.effects?.map((e) =>
            e.id === effectId
              ? { ...e, undoing: false, undone: true }
              : e,
          ),
        })));
      }
    },
    [applyUiAction],
  );

  if (!open) return null;

  return (
    <aside className="fixed inset-y-0 right-0 z-40 w-[420px] bg-paper border-l border-rule flex flex-col shadow-xl">
      <header className="flex items-center gap-2 px-4 py-2 border-b border-rule">
        <h2 className="serif text-[14px] font-semibold text-ink">Assistant</h2>
        {ctx.sweepUuid && (
          <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
            sweep · {ctx.sweepUuid.slice(7, 15)}
          </span>
        )}
        {ctx.runUuid && (
          <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
            run · {ctx.runUuid.slice(4, 12)}
          </span>
        )}
        <button
          type="button"
          onClick={() => setMsgs([])}
          disabled={msgs.length === 0 || pending}
          className="ml-auto mono text-[10.5px] uppercase tracking-wider text-ink-fade hover:text-ink disabled:opacity-40 disabled:cursor-not-allowed"
          title="Clear the conversation"
        >
          clear
        </button>
        <button
          type="button"
          onClick={onClose}
          className="mono text-[12px] text-ink-fade hover:text-accent"
          aria-label="Close"
        >
          ×
        </button>
      </header>

      <div ref={scrollerRef} className="flex-1 overflow-y-auto px-4 py-3 space-y-3 min-h-0">
        {msgs.length === 0 && (
          <div className="mono text-[11.5px] text-ink-fade italic">
            Try: "plot Cd vs Re for this sweep, log x" or "filter to failed runs".
          </div>
        )}
        {msgs.map((m, i) => (
          <MessageView key={i} msg={m} onUndo={undoEffect} />
        ))}
      </div>

      <footer className="border-t border-rule p-3">
        <div className="flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder="Ask the assistant…"
            rows={2}
            disabled={pending}
            className="flex-1 mono text-[12px] bg-paper border border-rule px-2 py-1.5 outline-none focus:border-accent resize-none text-ink placeholder:text-ink-fade leading-tight"
          />
          {pending ? (
            <button
              onClick={stop}
              className="mono text-[10.5px] uppercase tracking-wider border border-accent text-accent px-2 h-7 hover:bg-accent hover:text-paper transition-colors"
            >
              stop
            </button>
          ) : (
            <button
              onClick={send}
              disabled={!input.trim()}
              className="mono text-[10.5px] uppercase tracking-wider border border-ink-soft px-2 h-7 hover:bg-ink hover:text-paper transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              title="Send (Enter)"
            >
              send ▸
            </button>
          )}
        </div>
      </footer>
    </aside>
  );
}

// ─── Subcomponents ──────────────────────────────────────────────────────────

function MessageView({
  msg,
  onUndo,
}: {
  msg: Msg;
  onUndo: (effectId: string) => void;
}) {
  return (
    <div
      className={cn(
        "border-l-2 pl-3",
        msg.role === "user" ? "border-ink" : "border-accent",
      )}
    >
      <div className="mono text-[9.5px] uppercase tracking-wider text-ink-fade mb-1">
        {msg.role === "user" ? "you" : "assistant"}
      </div>
      {msg.content && (
        <div className="text-[13px] text-ink whitespace-pre-wrap leading-snug">
          {msg.content}
        </div>
      )}
      {msg.effects && msg.effects.length > 0 && (
        <div className="mt-2 space-y-1.5">
          {msg.effects.map((e) => (
            <ToolEffectCard
              key={e.id}
              effect={e}
              onUndo={() => onUndo(e.id)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function ToolEffectCard({
  effect,
  onUndo,
}: {
  effect: ToolEffect;
  onUndo: () => void;
}) {
  const a = effect.action;
  const label =
    a?.kind === "toast" ? a.message :
    a && "label" in a   ? a.label   : null;
  const status =
    effect.result === undefined ? "running"
    : a?.kind === "toast" && a.level === "warn" ? "warn"
    : "ok";

  // Determine the click-through target — only for navigate / invalidate
  // actions that already carry a path.
  const href =
    a?.kind === "navigate" ? a.to
    : a?.kind === "invalidate" ? a.navigate_to ?? null
    : null;

  const undoable = !!(a && "undo" in a && a.undo && !effect.undone);

  return (
    <div
      className={cn(
        "border px-2 py-1 mono text-[10.5px] leading-tight flex items-center gap-2",
        status === "ok"
          ? "border-rule bg-paper-2/60 text-ink-soft"
          : status === "warn"
            ? "border-accent/50 bg-accent-tint text-accent"
            : "border-rule bg-paper-2/30 text-ink-fade italic",
        effect.undone && "opacity-50 line-through",
      )}
    >
      <span className="uppercase tracking-wider text-ink-fade">
        {effect.name}
      </span>
      <span className="truncate flex-1" title={label ?? undefined}>
        {label ?? (effect.result ? "" : "…")}
      </span>
      {href && (
        <a
          href={href}
          className="text-accent hover:text-ink whitespace-nowrap"
          title="Open the affected artifact"
        >
          open ↗
        </a>
      )}
      {undoable && (
        <button
          type="button"
          onClick={onUndo}
          disabled={effect.undoing}
          className={cn(
            "text-ink-fade hover:text-accent whitespace-nowrap",
            effect.undoing && "opacity-50 cursor-wait",
          )}
          title="Reverse this action"
        >
          {effect.undoing ? "…" : "↶ undo"}
        </button>
      )}
    </div>
  );
}

function routeContext(path: string): { sweepUuid?: string; runUuid?: string } {
  // The router params aren't accessible from outside their route, so we
  // peel them out of the pathname directly. Cheap and stable.
  let m: RegExpMatchArray | null;
  if ((m = path.match(/^\/sweeps\/(sweep-[^/]+)/))) return { sweepUuid: m[1] };
  if ((m = path.match(/^\/runs\/(run-[^/]+)/)))     return { runUuid: m[1] };
  return {};
}
