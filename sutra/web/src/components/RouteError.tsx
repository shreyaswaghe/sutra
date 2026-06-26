import { Link, useRouter } from "@tanstack/react-router";

/** Default error UI for loader / render failures. Shows the message and
 *  offers a way OUT — back to home and a retry. Replaces TanStack
 *  Router's "Something went wrong / Hide Error" fallback. */
export function RouteError({ error, reset }: { error: Error; reset?: () => void }) {
  const router = useRouter();
  const msg    = error?.message ?? String(error);
  const is404  = /\b404\b|not found/i.test(msg);

  return (
    <div className="max-w-xl mx-auto py-16 space-y-5">
      <div className="eyebrow text-accent">{is404 ? "not found" : "error"}</div>
      <h1 className="serif text-[1.6rem] font-semibold text-ink leading-tight">
        {is404 ? "That artifact isn't here anymore" : "Something went wrong"}
      </h1>
      <pre className="mono text-[12px] text-ink-soft bg-paper-2 border border-rule p-3 whitespace-pre-wrap overflow-x-auto">
        {msg}
      </pre>
      <div className="flex items-center gap-3 pt-2">
        <Link
          to="/"
          className="mono text-[12px] uppercase tracking-wider border border-ink-soft text-ink hover:bg-ink hover:text-paper h-8 px-3 inline-flex items-center transition-colors"
        >
          ← back to sweeps
        </Link>
        <button
          type="button"
          onClick={() => {
            // First try the route's own reset (re-runs the loader).
            // If we don't have one, ask the router to invalidate everything.
            if (reset) reset();
            else router.invalidate();
          }}
          className="mono text-[12px] uppercase tracking-wider border border-rule text-ink-soft hover:text-ink hover:border-ink-soft h-8 px-3 inline-flex items-center transition-colors"
        >
          retry
        </button>
      </div>
    </div>
  );
}
