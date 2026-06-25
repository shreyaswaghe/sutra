/**
 * SSE consumer for /api/chat — POST-based, so EventSource is no good.
 * Uses fetch + a ReadableStream reader and yields parsed frames.
 *
 * The agent emits these frame types (see sutra/llm/agent.py):
 *   token        { content }
 *   tool_call    { name, args }
 *   tool_result  { name, content }
 *   ui_action    { name, action }    ← typed UI hint from action tools
 *   done         { }
 *   error        { content }
 */

export type ChatFrame =
  | { type: "token";       content: string }
  | { type: "tool_call";   name: string; args: Record<string, unknown> }
  | { type: "tool_result"; name: string; content: string }
  | { type: "ui_action";   name: string; action: UiAction }
  | { type: "done" }
  | { type: "error";       content: string };

export type UiAction =
  | { kind: "navigate";    to: string; label?: string;
      undo?: { tool: string; args: Record<string, unknown> } }
  | { kind: "invalidate";  query_keys: string[][]; navigate_to?: string;
      label?: string;
      undo?: { tool: string; args: Record<string, unknown> } }
  | { kind: "set_filter";  filter: string; label?: string }
  | { kind: "select_runs"; run_uuids: string[]; label?: string }
  | { kind: "toast";       level: "info" | "warn"; message: string };

export interface ChatMessageIn {
  role: "user" | "assistant";
  content: string;
}

export interface StreamChatBody {
  messages:    ChatMessageIn[];
  sweep_uuid?: string | null;
  run_uuid?:   string | null;
}

/**
 * POST /api/chat as a stream, yielding parsed SSE frames.
 *
 * Caller drives consumption in a for-await-of loop. Cancel by passing an
 * AbortSignal — the underlying fetch is torn down on abort.
 */
export async function* streamChat(
  body: StreamChatBody,
  signal?: AbortSignal,
): AsyncGenerator<ChatFrame, void, void> {
  const resp = await fetch("/api/chat", {
    method:  "POST",
    headers: { "content-type": "application/json" },
    body:    JSON.stringify(body),
    signal,
  });
  if (!resp.ok || !resp.body) {
    yield { type: "error",
            content: `chat HTTP ${resp.status} ${resp.statusText}` };
    return;
  }

  const reader  = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      buf += decoder.decode(value, { stream: true });

      // SSE frames are separated by blank lines. Each frame's "data:" line
      // carries the JSON payload from the agent.
      let sep: number;
      while ((sep = buf.indexOf("\n\n")) !== -1) {
        const frame = buf.slice(0, sep);
        buf = buf.slice(sep + 2);
        const line = frame.split("\n").find((l) => l.startsWith("data:"));
        if (!line) continue;
        const payload = line.slice(5).trimStart();
        if (!payload) continue;            // keepalive comment
        try {
          yield JSON.parse(payload) as ChatFrame;
        } catch {
          // Malformed frame — skip rather than tearing down the stream.
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
