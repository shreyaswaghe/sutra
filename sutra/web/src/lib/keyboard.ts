/** True when the active element is a text-entry control where typing
 *  shortcuts like `j` / `b` / `/` would otherwise eat the user's input. */
export function isTypingTarget(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  const tag = t.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (t.isContentEditable) return true;
  // CodeMirror renders a contenteditable inside a wrapper; the wrapper has
  // role="textbox". Catch it so vim-style shortcuts don't fire while the
  // user is editing code.
  if (t.getAttribute("role") === "textbox") return true;
  // Also bail when focus is inside a CodeMirror editor (the inner element
  // may not itself be contenteditable but its parent is).
  if (t.closest(".cm-editor")) return true;
  return false;
}
