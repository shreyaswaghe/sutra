import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { useQueryClient, useQuery } from "@tanstack/react-query";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import { api } from "@/lib/api";
import { streamChat, type UiAction } from "@/lib/chatStream";
import { broadcastInvalidate } from "@/lib/broadcast";
import { MentionPopup, type MentionCandidate } from "@/components/MentionPopup";
import { cn } from "@/lib/utils";
import { useDialog } from "@/lib/dialog";
import { isTypingTarget } from "@/lib/keyboard";
import "katex/dist/katex.min.css";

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

  // Live transient chat persists in localStorage so reloads / hard navs /
  // new tabs don't lose the conversation. BroadcastChannel keeps multiple
  // tabs in sync. A *saved session* is the same shape but DB-backed —
  // `sessionUuid` (when set) ties the local msgs to a row that auto-saves
  // back via a debounced PATCH.
  const initial = useMemo(loadStoredState, []);
  const [msgs, setMsgs] = useState<Msg[]>(initial.msgs);
  const [sessionUuid, setSessionUuid] = useState<string | null>(initial.sessionUuid);
  const [sessionName, setSessionName] = useState<string | null>(initial.sessionName);
  useEffect(() => {
    saveStoredState({ msgs, sessionUuid, sessionName });
    chatChannel()?.postMessage({ type: "chat:update", msgs, sessionUuid, sessionName });
  }, [msgs, sessionUuid, sessionName]);
  useEffect(() => {
    const ch = chatChannel();
    if (!ch) return;
    const onMsg = (e: MessageEvent<{
      type: string; msgs: Msg[];
      sessionUuid?: string | null; sessionName?: string | null;
    }>) => {
      if (e.data?.type !== "chat:update") return;
      // Light dedup: only adopt if the incoming list differs structurally.
      setMsgs((prev) =>
        prev.length === e.data.msgs.length &&
        prev.every((m, i) => m.content === e.data.msgs[i]?.content)
          ? prev
          : e.data.msgs,
      );
      if (e.data.sessionUuid !== undefined) setSessionUuid(e.data.sessionUuid ?? null);
      if (e.data.sessionName !== undefined) setSessionName(e.data.sessionName ?? null);
    };
    ch.addEventListener("message", onMsg);
    return () => ch.removeEventListener("message", onMsg);
  }, []);

  // Debounced auto-save: when the panel is bound to a saved session and
  // msgs change, push the new transcript to the server after a short
  // idle. Skip while streaming so we don't thrash the API token-by-token.
  const saveTimer = useRef<number | null>(null);
  useEffect(() => {
    if (!sessionUuid) return;
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      api.updateChatSession(sessionUuid, { messages: msgs }).catch(() => {});
    }, 1500);
    return () => {
      if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    };
  }, [msgs, sessionUuid]);

  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollerRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  // ── @-mention popup ─────────────────────────────────────────────────────
  // mentions: list of {label, uuid} that the user inserted via the popup.
  // On send, we substitute each label occurrence with its uuid so the LLM
  // gets the unambiguous identifier even though the user sees a name.
  const [mentions, setMentions] = useState<{ label: string; uuid: string }[]>([]);
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);
  const [mentionAnchor, setMentionAnchor] = useState<{ x: number; y: number } | null>(null);
  const mentionRangeRef = useRef<{ start: number; end: number } | null>(null);

  /** Inspect the cursor: if the word it's in starts with '@', show popup. */
  const updateMentionState = useCallback(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    const pos = ta.selectionStart ?? 0;
    const value = ta.value;
    // Walk back from cursor to find the start of the current @-token.
    let i = pos;
    while (i > 0 && !/\s/.test(value[i - 1])) i--;
    if (value[i] !== "@") {
      setMentionQuery(null);
      setMentionAnchor(null);
      mentionRangeRef.current = null;
      return;
    }
    const query = value.slice(i + 1, pos);
    if (query.includes(" ")) {                  // multi-word, not a mention
      setMentionQuery(null);
      setMentionAnchor(null);
      return;
    }
    mentionRangeRef.current = { start: i, end: pos };
    setMentionQuery(query);
    const rect = ta.getBoundingClientRect();
    // Stable-identity update — only mint a new object when the position
    // actually changes. Otherwise the popup sees a new `anchor` reference
    // on every keystroke and resets keyboard selection to the top.
    setMentionAnchor((prev) =>
      prev && prev.x === rect.left && prev.y === rect.top
        ? prev
        : { x: rect.left, y: rect.top }
    );
  }, []);

  const onSelectMention = useCallback((c: MentionCandidate) => {
    const ta = textareaRef.current;
    const range = mentionRangeRef.current;
    if (!ta || !range) return;
    // Replace `@<query>` with `@<label> ` (trailing space ends the token).
    const before = ta.value.slice(0, range.start);
    const after  = ta.value.slice(range.end);
    const insert = `@${c.label} `;
    const next = before + insert + after;
    setInput(next);
    setMentions((prev) =>
      prev.some((m) => m.label === c.label) ? prev : [...prev, { label: c.label, uuid: c.uuid }]
    );
    setMentionQuery(null);
    setMentionAnchor(null);
    mentionRangeRef.current = null;
    // Restore the cursor after the inserted token.
    requestAnimationFrame(() => {
      ta.focus();
      const newPos = range.start + insert.length;
      ta.setSelectionRange(newPos, newPos);
    });
  }, []);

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

    // Substitute `@<label>` tokens with the matching uuid so the LLM gets
    // the unambiguous identifier. Only first occurrence per inserted
    // mention is rewritten; if the user typed the same name themselves
    // without using the popup, leave it for server-side resolution.
    let wireText = text;
    for (const m of mentions) {
      const token = `@${m.label}`;
      const idx = wireText.indexOf(token);
      if (idx >= 0) {
        wireText = wireText.slice(0, idx) + m.uuid + wireText.slice(idx + token.length);
      }
    }

    const userMsg: Msg = { role: "user", content: text };  // display the names
    const assistantMsg: Msg = { role: "assistant", content: "", effects: [] };

    setMsgs((prev) => [...prev, userMsg, assistantMsg]);
    setInput("");
    setMentions([]);
    setPending(true);
    abortRef.current = new AbortController();

    // History the API sees: most recent turn has UUIDs substituted in.
    const historyDisplay = [...msgs, userMsg];
    const history = historyDisplay.map((m, i) => ({
      role: m.role,
      content: i === historyDisplay.length - 1 ? wireText : m.content,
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

  // ── session management ───────────────────────────────────────────────
  const sessionsQuery = useQuery({
    queryKey: ["chat-sessions"] as const,
    queryFn:  () => api.listChatSessions(),
    staleTime: 30_000,
  });

  const refreshSessions = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["chat-sessions"] });
  }, [qc]);

  const dialog = useDialog();

  const newChat = useCallback(async () => {
    if (msgs.length > 0 && !await dialog.confirm(
      "Start a new chat? Unsaved messages will be lost.",
      { okLabel: "New chat" }
    )) return;
    setMsgs([]);
    setSessionUuid(null);
    setSessionName(null);
  }, [msgs.length, dialog]);

  const saveAs = useCallback(async () => {
    const name = await dialog.prompt("Name this session:",
                                     { default: sessionName ?? "Untitled" });
    if (!name) return;
    try {
      const created = await api.createChatSession({ name, messages: msgs });
      setSessionUuid(created.uuid);
      setSessionName(created.name);
      refreshSessions();
    } catch (e) {
      await dialog.alert(`Could not save session: ${e}`, { tone: "danger" });
    }
  }, [msgs, sessionName, refreshSessions, dialog]);

  const renameSession = useCallback(async () => {
    if (!sessionUuid) return;
    const next = await dialog.prompt("Rename session:",
                                     { default: sessionName ?? "" });
    if (!next || next === sessionName) return;
    try {
      await api.updateChatSession(sessionUuid, { name: next });
      setSessionName(next);
      refreshSessions();
    } catch (e) {
      await dialog.alert(`Rename failed: ${e}`, { tone: "danger" });
    }
  }, [sessionUuid, sessionName, refreshSessions, dialog]);

  const deleteSession = useCallback(async () => {
    if (!sessionUuid) return;
    if (!await dialog.confirm(
      `Delete session "${sessionName ?? sessionUuid}"?`,
      { tone: "danger", okLabel: "Delete" }
    )) return;
    try {
      await api.deleteChatSession(sessionUuid);
      setSessionUuid(null);
      setSessionName(null);
      setMsgs([]);
      refreshSessions();
    } catch (e) {
      await dialog.alert(`Delete failed: ${e}`, { tone: "danger" });
    }
  }, [sessionUuid, sessionName, refreshSessions, dialog]);

  // Chat-panel global shortcuts. Cmd-Shift-N → new chat,
  // Cmd-S → save / save-as session. Mounted only when the panel is open.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (!mod) return;
      // Cmd-Shift-N — new chat. Skip if typing in another input on the page;
      // the chat textarea is allowed (we intercept there too).
      if (e.shiftKey && e.key.toLowerCase() === "n") {
        e.preventDefault();
        newChat();
        return;
      }
      if (e.key.toLowerCase() === "s") {
        // Don't fight a CodeMirror Cmd-S inside the code editor.
        if (isTypingTarget(e.target)) return;
        e.preventDefault();
        if (sessionUuid) {
          // Already a saved session — re-save / rename via prompt is the
          // closest analogue. Fire renameSession only if user explicitly
          // wants it; for now, no-op (the session auto-persists).
          return;
        }
        saveAs();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [newChat, saveAs, sessionUuid]);

  const loadSession = useCallback(async (uuid: string) => {
    if (msgs.length > 0 && !sessionUuid &&
        !await dialog.confirm(
          "Load another session? Unsaved messages will be lost.",
          { okLabel: "Load" }
        )) return;
    try {
      const sess = await api.getChatSession(uuid);
      setMsgs(sess.messages as Msg[]);
      setSessionUuid(sess.uuid);
      setSessionName(sess.name);
    } catch (e) {
      await dialog.alert(`Load failed: ${e}`, { tone: "danger" });
    }
  }, [msgs.length, sessionUuid, dialog]);

  const [menuOpen, setMenuOpen] = useState(false);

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
      <header className="flex items-center gap-2 px-4 py-2 border-b border-rule relative">
        <h2 className="serif text-[14px] font-semibold text-ink">Assistant</h2>
        {sessionName && (
          <span
            className="mono text-[11px] text-accent tabular truncate max-w-[120px]"
            title={`Session: ${sessionName}`}
          >
            · {sessionName}
          </span>
        )}
        {!sessionName && ctx.sweepUuid && (
          <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
            sweep · {ctx.sweepUuid.slice(7, 15)}
          </span>
        )}
        {!sessionName && ctx.runUuid && (
          <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
            run · {ctx.runUuid.slice(4, 12)}
          </span>
        )}
        <button
          type="button"
          onClick={() => setMenuOpen((v) => !v)}
          className="ml-auto mono text-[10.5px] uppercase tracking-wider text-ink-soft hover:text-ink"
          title="Sessions"
        >
          sessions ▾
        </button>
        {menuOpen && (
          <SessionMenu
            sessions={sessionsQuery.data ?? []}
            currentUuid={sessionUuid}
            onNew={() => { setMenuOpen(false); newChat(); }}
            onSaveAs={() => { setMenuOpen(false); saveAs(); }}
            onRename={() => { setMenuOpen(false); renameSession(); }}
            onDelete={() => { setMenuOpen(false); deleteSession(); }}
            onLoad={(uuid) => { setMenuOpen(false); loadSession(uuid); }}
            onTogglePinned={async (s) => {
              try {
                await api.updateChatSession(s.uuid, { pinned: !s.pinned });
                refreshSessions();
              } catch {}
            }}
            onClose={() => setMenuOpen(false)}
          />
        )}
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
            Try: "describe the highest-impact observable", "plot the main result vs the swept parameter, log x", or "filter to failed runs".
          </div>
        )}
        {msgs.map((m, i) => (
          <MessageView key={i} msg={m} onUndo={undoEffect} />
        ))}
      </div>

      <footer className="border-t border-rule p-3">
        <div className="flex items-end gap-2">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              // Defer until React commits the new value to the DOM, then
              // re-inspect the cursor position.
              requestAnimationFrame(updateMentionState);
            }}
            onClick={updateMentionState}
            onKeyUp={(e) => {
              // Skip the popup's own navigation keys — those don't change
              // the @-token, and re-running updateMentionState here would
              // clobber the popup's selection on every arrow press.
              if (mentionAnchor &&
                  ["Enter", "Tab", "ArrowUp", "ArrowDown", "Escape"].includes(e.key)) {
                return;
              }
              updateMentionState();
            }}
            onKeyDown={(e) => {
              // Let the popup handle Enter/Tab/Arrows when it's open.
              if (mentionAnchor &&
                  ["Enter", "Tab", "ArrowUp", "ArrowDown", "Escape"].includes(e.key)) {
                return;
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder="Ask the assistant… (use @ to reference a sweep / run / plot)"
            rows={2}
            disabled={pending}
            className="flex-1 mono text-[12px] bg-paper border border-rule px-2 py-1.5 outline-none focus:border-accent resize-none text-ink placeholder:text-ink-fade leading-tight"
          />
          <MentionPopup
            query={mentionQuery ?? ""}
            anchor={mentionQuery !== null ? mentionAnchor : null}
            onSelect={onSelectMention}
            onClose={() => {
              setMentionQuery(null);
              setMentionAnchor(null);
            }}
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
      {msg.content && msg.role === "assistant" && inlinePlotThumbs(msg.content).length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {inlinePlotThumbs(msg.content)}
        </div>
      )}
      {msg.content && (
        msg.role === "assistant" ? (
          <div className="text-[13px] text-ink leading-snug chat-md">
            <Markdown
              remarkPlugins={[remarkGfm, remarkMath]}
              rehypePlugins={[rehypeKatex]}
              components={{
                // No className overrides on <p>/<li> — typography lives in
                // index.css under .chat-md so it stays editable centrally.
                p:  ({ children }) => <p>{renderInlineRefs(children)}</p>,
                li: ({ children }) => <li>{renderInlineRefs(children)}</li>,
                // react-markdown v10 dropped the `inline` prop. Every `<code>`
                // is now rendered the inline way; the `<pre>` override below
                // handles fenced blocks separately.
                code: ({ children }) => {
                  const text = String(children ?? "").trim();
                  const m = text.match(
                    /^(nplot-|sweep-|run-|resource-|study-|obs-|obsval-)[0-9a-f-]{8,}$/,
                  );
                  if (m) {
                    const kind = prefixToKind(m[1]);
                    const href = kind ? uuidLinkFor(kind, text) : "";
                    if (href) {
                      return (
                        <Link
                          to={href as never}
                          title={text}
                          resetScroll={false}
                          className="mono text-[11.5px] bg-paper-2 px-1 py-0.5 text-accent underline decoration-dotted"
                        >
                          {text.slice(0, 16)}…
                        </Link>
                      );
                    }
                  }
                  return <code className="mono text-[11.5px] bg-paper-2 px-1 py-0.5">{children}</code>;
                },
                pre: ({ children }) => (
                  <pre className="mono text-[11px] bg-paper-2 p-2 my-2 overflow-x-auto">
                    {children}
                  </pre>
                ),
              }}
            >
              {msg.content}
            </Markdown>
          </div>
        ) : (
          <div className="text-[13px] text-ink whitespace-pre-wrap leading-snug">
            {msg.content}
          </div>
        )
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
        <Link
          to={href as never}
          resetScroll={false}
          className="text-accent hover:text-ink whitespace-nowrap"
          title="Open the affected artifact"
        >
          open ↗
        </Link>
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

// ─── Inline reference enrichment ────────────────────────────────────────────
// When the assistant's text contains a uuid like 'nplot-abc…' or 'run-xyz…',
// turn it into a link to the artifact + (for plots) render a small thumbnail
// inline below the message. Recognised prefixes mirror the catalogue model.

const UUID_RE = /\b(nplot-|sweep-|run-|resource-|study-|obs-|obsval-)[0-9a-f]{8}(?:-[0-9a-f]{4,12})*\b/g;

function prefixToKind(p: string): "plot" | "sweep" | "run" | "resource" | "study" | "obs" | null {
  if (p === "nplot-") return "plot";
  if (p === "sweep-") return "sweep";
  if (p === "run-") return "run";
  if (p === "resource-") return "resource";
  if (p === "study-") return "study";
  if (p === "obs-") return "obs";
  if (p === "obsval-") return "obs";
  return null;
}

function uuidLinkFor(kind: string, uuid: string): string {
  switch (kind) {
    case "plot":     return `/plots/${uuid}`;
    case "sweep":    return `/sweeps/${uuid}`;
    case "run":      return `/runs/${uuid}`;
    case "resource": return `/resources/${uuid}`;
    default:         return "";
  }
}

/** Walk the rendered children and split runs of text on UUID matches. */
function renderInlineRefs(children: React.ReactNode): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child !== "string") return child;
    if (!UUID_RE.test(child)) return child;
    UUID_RE.lastIndex = 0;
    const parts: React.ReactNode[] = [];
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = UUID_RE.exec(child)) !== null) {
      if (m.index > last) parts.push(child.slice(last, m.index));
      const uuid = m[0];
      const kind = prefixToKind(m[1])!;
      const href = uuidLinkFor(kind, uuid);
      if (href) {
        parts.push(
          <Link
            key={`${uuid}-${m.index}`}
            to={href as never}
            resetScroll={false}
            className="mono text-accent underline decoration-dotted"
            title={uuid}
          >
            {uuid.slice(0, 16)}…
          </Link>,
        );
      } else {
        parts.push(<code key={`${uuid}-${m.index}`} className="mono text-[11.5px]">{uuid}</code>);
      }
      last = m.index + m[0].length;
    }
    if (last < child.length) parts.push(child.slice(last));
    return <>{parts}</>;
  });
}

function PlotThumb({ uuid }: { uuid: string }) {
  // Hits /render for code_plots; for JSON-config plots the URL 404s and the
  // <img> falls back to nothing. Cheap, no extra fetch logic.
  return (
    <Link
      to="/plots/$plotId"
      params={{ plotId: uuid }}
      resetScroll={false}
      className="block w-fit my-2"
      title={uuid}
    >
      <img
        src={`/api/named-plots/${uuid}/render`}
        alt=""
        loading="lazy"
        className="max-w-[280px] max-h-[180px] border border-rule hover:border-accent transition-colors"
      />
    </Link>
  );
}

function inlinePlotThumbs(content: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  const seen = new Set<string>();
  let m: RegExpExecArray | null;
  UUID_RE.lastIndex = 0;
  while ((m = UUID_RE.exec(content)) !== null) {
    if (m[1] !== "nplot-") continue;
    const uuid = m[0];
    if (seen.has(uuid)) continue;
    seen.add(uuid);
    out.push(<PlotThumb key={uuid} uuid={uuid} />);
  }
  return out;
}

// ─── Session menu (header dropdown) ─────────────────────────────────────────

interface SessionRow {
  uuid: string;
  name: string;
  pinned: boolean;
  updated_at: string | null;
}

function SessionMenu({
  sessions,
  currentUuid,
  onNew,
  onSaveAs,
  onRename,
  onDelete,
  onLoad,
  onTogglePinned,
  onClose,
}: {
  sessions: SessionRow[];
  currentUuid: string | null;
  onNew: () => void;
  onSaveAs: () => void;
  onRename: () => void;
  onDelete: () => void;
  onLoad: (uuid: string) => void;
  onTogglePinned: (s: SessionRow) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  return (
    <div
      ref={ref}
      className="absolute right-4 top-[42px] z-40 bg-paper border border-rule shadow-xl w-[280px] max-h-[400px] flex flex-col"
    >
      <div className="flex border-b border-rule">
        <MenuButton onClick={onNew} title="Start fresh">+ new</MenuButton>
        <MenuButton onClick={onSaveAs} title="Snapshot current chat to the DB">
          {currentUuid ? "save as…" : "save"}
        </MenuButton>
        {currentUuid && (
          <>
            <MenuButton onClick={onRename}>rename</MenuButton>
            <MenuButton onClick={onDelete} danger>delete</MenuButton>
          </>
        )}
      </div>
      <div className="overflow-y-auto flex-1 py-0.5">
        {sessions.length === 0 && (
          <div className="px-3 py-3 mono text-[11px] text-ink-fade italic">
            no saved sessions yet
          </div>
        )}
        {sessions.map((s) => {
          const active = s.uuid === currentUuid;
          return (
            <div
              key={s.uuid}
              className={cn(
                "flex items-center gap-2 px-3 py-1.5 transition-colors",
                active ? "bg-paper-2 text-ink" : "text-ink hover:bg-paper-2/60",
              )}
            >
              <button
                type="button"
                onClick={() => onTogglePinned(s)}
                title={s.pinned ? "Un-pin" : "Pin to top"}
                className={cn(
                  "mono text-[12px] leading-none",
                  s.pinned ? "text-accent" : "text-ink-fade hover:text-ink",
                )}
              >
                {s.pinned ? "★" : "☆"}
              </button>
              <button
                type="button"
                onClick={() => onLoad(s.uuid)}
                className="flex-1 text-left text-[12px] truncate"
                title={`${s.name} (${s.uuid})`}
              >
                {s.name}
              </button>
              {active && (
                <span className="mono text-[9px] uppercase tracking-wider text-accent">
                  open
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function MenuButton({
  children,
  onClick,
  title,
  danger,
}: {
  children: React.ReactNode;
  onClick: () => void;
  title?: string;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className={cn(
        "flex-1 px-2 py-1.5 mono text-[10.5px] uppercase tracking-wider transition-colors",
        "border-r border-rule last:border-r-0",
        danger
          ? "text-accent hover:bg-accent hover:text-paper"
          : "text-ink-soft hover:bg-paper-2 hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}

// ─── Chat persistence ───────────────────────────────────────────────────────
// localStorage backs the live transient chat. One key for the current
// conversation — DB-backed bookmarked sessions are a separate feature.

const CHAT_STORE_KEY = "sutra:chat:current";

interface StoredChatState {
  msgs: Msg[];
  sessionUuid: string | null;
  sessionName: string | null;
}

function loadStoredState(): StoredChatState {
  try {
    const raw = localStorage.getItem(CHAT_STORE_KEY);
    if (!raw) return { msgs: [], sessionUuid: null, sessionName: null };
    const parsed = JSON.parse(raw);
    // Backward compat: old key stored just the messages array.
    if (Array.isArray(parsed)) {
      return { msgs: parsed, sessionUuid: null, sessionName: null };
    }
    return {
      msgs:        Array.isArray(parsed.msgs) ? parsed.msgs : [],
      sessionUuid: typeof parsed.sessionUuid === "string" ? parsed.sessionUuid : null,
      sessionName: typeof parsed.sessionName === "string" ? parsed.sessionName : null,
    };
  } catch {
    return { msgs: [], sessionUuid: null, sessionName: null };
  }
}

function saveStoredState(s: StoredChatState): void {
  try {
    localStorage.setItem(CHAT_STORE_KEY, JSON.stringify(s));
  } catch {
    // QuotaExceededError, etc. — best-effort.
  }
}

let _chatChannel: BroadcastChannel | null = null;
function chatChannel(): BroadcastChannel | null {
  if (typeof BroadcastChannel === "undefined") return null;
  if (_chatChannel === null) _chatChannel = new BroadcastChannel("sutra:chat");
  return _chatChannel;
}

function routeContext(path: string): { sweepUuid?: string; runUuid?: string } {
  // The router params aren't accessible from outside their route, so we
  // peel them out of the pathname directly. Cheap and stable.
  let m: RegExpMatchArray | null;
  if ((m = path.match(/^\/sweeps\/(sweep-[^/]+)/))) return { sweepUuid: m[1] };
  if ((m = path.match(/^\/runs\/(run-[^/]+)/)))     return { runUuid: m[1] };
  return {};
}
