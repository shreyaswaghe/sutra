/**
 * Cross-tab cache invalidation via BroadcastChannel.
 *
 * When a write lands in one tab (LLM action tool, manual edit, hand-curated
 * pin), this module emits a message that every other tab listens for and
 * uses to invalidate matching React Query keys. The result: open Sutra
 * twice, edit a plot in tab A, see tab B's plot list refresh.
 *
 * Keys travel verbatim. Each tab still applies them through its own
 * QueryClient, so de-dup and refetching policy stay local.
 *
 * The channel is best-effort. Browsers without BroadcastChannel (very old
 * Safari) fall back to a no-op — single-tab behaviour stays unchanged.
 */
import type { QueryClient } from "@tanstack/react-query";

const CHANNEL_NAME = "sutra:invalidate";

interface InvalidateMessage {
  type: "invalidate";
  query_keys: unknown[][];
  /** Origin tag — receivers ignore their own broadcasts to avoid loops. */
  origin: string;
}

const ORIGIN =
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;

let _channel: BroadcastChannel | null = null;

function channel(): BroadcastChannel | null {
  if (typeof BroadcastChannel === "undefined") return null;
  if (_channel === null) _channel = new BroadcastChannel(CHANNEL_NAME);
  return _channel;
}

/** Broadcast that the given query keys are stale in every other tab. */
export function broadcastInvalidate(keys: unknown[][]): void {
  const ch = channel();
  if (!ch || keys.length === 0) return;
  const msg: InvalidateMessage = { type: "invalidate", query_keys: keys, origin: ORIGIN };
  try {
    ch.postMessage(msg);
  } catch {
    // BroadcastChannel can throw on closed contexts (tab being torn down);
    // ignore.
  }
}

/** Subscribe to invalidation broadcasts. Returns an unsubscribe function. */
export function subscribeBroadcasts(qc: QueryClient): () => void {
  const ch = channel();
  if (!ch) return () => {};
  const onMessage = (ev: MessageEvent<InvalidateMessage>) => {
    const data = ev.data;
    if (!data || data.type !== "invalidate") return;
    if (data.origin === ORIGIN) return;     // our own echo
    for (const key of data.query_keys) {
      qc.invalidateQueries({ queryKey: key });
    }
  };
  ch.addEventListener("message", onMessage);
  return () => ch.removeEventListener("message", onMessage);
}
