import { useState } from "react";
import { cn } from "@/lib/utils";

interface Props {
  text: string;
  className?: string;
  /** Aria/title prefix for accessibility. */
  label?: string;
  /** Small hint text shown on hover. Default "copy". Set to e.g. "copy uuid"
   *  to clarify what's being copied when the visible content is not the
   *  copyable string itself (e.g., an observable name → UUID). */
  hint?: string;
  /** Underline the children on hover with a dotted style — useful when the
   *  visible text doesn't look obviously interactive. */
  underline?: boolean;
  /** Optional content to render inside the button (e.g., the text itself). */
  children?: React.ReactNode;
}

/** Click-to-copy button. Shows a brief "copied" affordance on success. */
export function CopyButton({
  text,
  className,
  label = "copy",
  hint = "copy",
  underline = false,
  children,
}: Props) {
  const [copied, setCopied] = useState(false);

  function onClick() {
    if (!navigator.clipboard) return;
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    });
  }

  return (
    <button
      type="button"
      onClick={onClick}
      title={copied ? "copied" : `${label}: ${text}`}
      aria-label={`Copy ${label}`}
      className={cn(
        "inline-flex items-baseline gap-1.5 group/copy cursor-pointer",
        "transition-colors",
        className,
      )}
    >
      <span
        className={cn(
          underline &&
            "group-hover/copy:underline decoration-dotted underline-offset-[3px] decoration-ink-fade",
        )}
      >
        {children}
      </span>
      <span
        aria-hidden
        className={cn(
          "mono text-[10px] uppercase tracking-wider leading-none transition-colors",
          copied
            ? "text-positive"
            : "text-ink-fade/0 group-hover/copy:text-ink-soft",
        )}
      >
        {copied ? "copied ✓" : hint}
      </span>
    </button>
  );
}
