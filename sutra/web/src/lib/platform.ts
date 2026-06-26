/** Mac uses the Command key, every other platform uses Control. The web UI
 *  surfaces this in shortcut hints — `⌘ K` on a Mac, `Ctrl K` on Linux /
 *  Windows. The actual key handler (in AppShell) accepts BOTH metaKey and
 *  ctrlKey on every platform, so this constant only affects display. */
const ua = typeof navigator !== "undefined" ? navigator.userAgent : "";
const platform = typeof navigator !== "undefined" ? navigator.platform : "";

export const IS_MAC = /mac|iphone|ipad|ipod/i.test(platform || ua);

export const MOD_KEY = IS_MAC ? "⌘" : "Ctrl";

/** Pretty-format a shortcut like ("k") → "⌘ K" / "Ctrl K". Two-char modifier
 *  keys (Ctrl) get a space; single-glyph modifiers (⌘) too — keeps the
 *  cheatsheet aligned. */
export function fmtShortcut(key: string): string {
  return `${MOD_KEY} ${key.toUpperCase()}`;
}
