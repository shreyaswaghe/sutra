import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import {
  copyToClipboard,
  openInNewTab,
  useContextMenu,
  type ContextMenuItem,
} from "@/components/ContextMenu";

// ─── Per-kind context-menu factories ─────────────────────────────────────────
//
// Each menu set follows the same shape so users build a stable mental model:
// "Open" / "Open in new tab" / kind-specific actions / "Copy UUID".

type Entry =
  | ContextMenuItem
  | { type: "separator" };

function navItem(label: string, href: string, icon = "↵"): ContextMenuItem {
  // Using window.location.assign rather than router.navigate keeps this
  // module free of router-context dependencies. The full-page navigation
  // re-mounts the app, which is acceptable here — these are infrequent
  // user-initiated jumps, not in-page state changes.
  return { label, icon, onSelect: () => window.location.assign(href) };
}

function newTabItem(label: string, href: string): ContextMenuItem {
  return {
    label,
    icon: "↗",
    onSelect: () => openInNewTab(href),
    shortcut: "⌘-click",
  };
}

function copyItem(uuid: string): ContextMenuItem {
  return { label: "Copy UUID", icon: "⎘", onSelect: () => copyToClipboard(uuid) };
}

export function runMenuItems(uuid: string): Entry[] {
  return [
    navItem("Open run", `/runs/${uuid}`),
    newTabItem("Open in new tab", `/runs/${uuid}`),
    { type: "separator" },
    copyItem(uuid),
  ];
}

export function sweepMenuItems(uuid: string): Entry[] {
  return [
    navItem("Open sweep", `/sweeps/${uuid}`),
    newTabItem("Open in new tab", `/sweeps/${uuid}`),
    { type: "separator" },
    navItem("View resources", `/resources?sweep=${uuid}`, "📦"),
    { type: "separator" },
    copyItem(uuid),
  ];
}

export function plotMenuItems(uuid: string): Entry[] {
  return [
    navItem("Open plot", `/plots/${uuid}`),
    newTabItem("Open in new tab", `/plots/${uuid}`),
    { type: "separator" },
    copyItem(uuid),
  ];
}

export function resourceMenuItems(uuid: string, path?: string | null): Entry[] {
  const out: Entry[] = [
    navItem("Open resource", `/resources/${uuid}`),
    newTabItem("Open in new tab", `/resources/${uuid}`),
    { type: "separator" },
    {
      label: "Download bytes",
      icon: "⤓",
      onSelect: () => openInNewTab(`/api/resources/${uuid}/download`),
    },
    {
      label: "Open inline",
      icon: "↗",
      onSelect: () =>
        openInNewTab(`/api/resources/${uuid}/download?inline=true`),
    },
    { type: "separator" },
    copyItem(uuid),
  ];
  if (path) {
    out.push({
      label: "Copy filesystem path",
      icon: "⎘",
      onSelect: () => copyToClipboard(path),
    });
  }
  return out;
}

// ─── Link components ─────────────────────────────────────────────────────────
//
// Drop-in replacements for the per-kind TanStack `<Link>` calls. They render
// exactly the same Link, plus a right-click context menu portal — so any
// existing styling, params handling, or title prop keeps working.

interface BaseProps {
  children: ReactNode;
  className?: string;
  title?: string;
  /** Forwarded to the underlying Link; useful when the parent wants to keep
   *  its own onClick (e.g. close a modal) alongside navigation. */
  onClick?: (e: React.MouseEvent) => void;
  /** Default true — Link scrolls the new page to top. Pass false for in-page
   *  successor navigation (prev/next arrows) so the user keeps their scroll
   *  position across runs. */
  resetScroll?: boolean;
}

export function RunLink({
  uuid,
  children,
  className,
  title,
  onClick,
  resetScroll,
  search,
}: BaseProps & {
  uuid: string;
  /** Forwarded to the underlying Link as the search payload. Used to carry
   *  sweep-page sort/filter state into the run page so its prev/next nav
   *  honours the same sequence. */
  search?: Record<string, unknown>;
}) {
  const ctx = useContextMenu(runMenuItems(uuid));
  return (
    <>
      <Link
        to="/runs/$runUuid"
        params={{ runUuid: uuid }}
        search={search as never}
        className={className}
        title={title}
        onClick={onClick}
        resetScroll={resetScroll}
        {...ctx.triggerProps}
      >
        {children}
      </Link>
      {ctx.menu}
    </>
  );
}

export function SweepLink({
  uuid,
  children,
  className,
  title,
  onClick,
}: BaseProps & { uuid: string }) {
  const ctx = useContextMenu(sweepMenuItems(uuid));
  return (
    <>
      <Link
        to="/sweeps/$sweepUuid"
        params={{ sweepUuid: uuid }}
        className={className}
        title={title}
        onClick={onClick}
        {...ctx.triggerProps}
      >
        {children}
      </Link>
      {ctx.menu}
    </>
  );
}

export function PlotLink({
  uuid,
  children,
  className,
  title,
  onClick,
}: BaseProps & { uuid: string }) {
  const ctx = useContextMenu(plotMenuItems(uuid));
  return (
    <>
      <Link
        to="/plots/$plotId"
        params={{ plotId: uuid }}
        className={className}
        title={title}
        onClick={onClick}
        {...ctx.triggerProps}
      >
        {children}
      </Link>
      {ctx.menu}
    </>
  );
}

export function ResourceLink({
  uuid,
  path,
  children,
  className,
  title,
  onClick,
}: BaseProps & { uuid: string; path?: string | null }) {
  const ctx = useContextMenu(resourceMenuItems(uuid, path));
  return (
    <>
      <Link
        to="/resources/$resourceUuid"
        params={{ resourceUuid: uuid }}
        className={className}
        title={title}
        onClick={onClick}
        {...ctx.triggerProps}
      >
        {children}
      </Link>
      {ctx.menu}
    </>
  );
}
