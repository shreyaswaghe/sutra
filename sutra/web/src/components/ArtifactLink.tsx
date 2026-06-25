import { Link } from "@tanstack/react-router";
import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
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

/** Inline thumbnail for the hover-preview on code_plot menu entries.
 *  Uses the cached `/render` endpoint — server-side cache keyed by
 *  (script × runs-in-scope) so repeat hovers hit memory immediately. */
function plotHoverPreview(plotUuid: string) {
  return (
    <img
      src={`/api/named-plots/${plotUuid}/render`}
      alt=""
      className="w-full h-full object-contain bg-paper-2"
      loading="eager"
    />
  );
}

interface PlotItem { uuid: string; name: string; plot_type?: string | null }

/** Built lazily by useSweepContextMenu — plots are fetched on right-click,
 *  so the items list grows when the data arrives. `loading` shows a single
 *  italic placeholder; an empty array shows nothing (no plots configured).
 *  code_plot entries also get a hover-preview thumbnail. */
export function sweepMenuItems(
  uuid: string,
  plots?: PlotItem[],
  loading?: boolean,
): Entry[] {
  const head: Entry[] = [
    navItem("Open sweep", `/sweeps/${uuid}`),
    newTabItem("Open in new tab", `/sweeps/${uuid}`),
    { type: "separator" },
    navItem("View resources", `/resources?sweep=${uuid}`, "📦"),
  ];
  const plotSection: Entry[] = [];
  if (loading) {
    plotSection.push(
      { type: "separator" },
      // Loading placeholder. Not clickable in any useful way; using a
      // disabled-looking onSelect that closes the menu is fine.
      { label: "Loading plots…", icon: "·", onSelect: () => { /* noop */ } },
    );
  } else if (plots && plots.length > 0) {
    plotSection.push({ type: "separator" });
    // Cap at 8 — keeps the menu from running off-screen for sweeps with
    // many named plots. The full list is still on the sweep detail page.
    for (const p of plots.slice(0, 8)) {
      plotSection.push({
        label:    p.name || p.uuid,
        icon:     "▸",
        onSelect: () => window.location.assign(`/plots/${p.uuid}`),
        // Hover thumbnail only for code_plots — the render endpoint
        // returns 400 for other plot types.
        hoverPreview:
          p.plot_type === "code_plot" ? plotHoverPreview(p.uuid) : undefined,
      });
    }
    if (plots.length > 8) {
      plotSection.push({
        label: `… ${plots.length - 8} more on sweep page`,
        icon: "·",
        onSelect: () => window.location.assign(`/sweeps/${uuid}`),
      });
    }
  }
  return [...head, ...plotSection, { type: "separator" }, copyItem(uuid)];
}

/** Combines useContextMenu + a lazy fetch of sweepNamedPlots gated by the
 *  open signal. The query fires on first right-click and is cached for
 *  30s so subsequent right-clicks paint plot items immediately. */
export function useSweepContextMenu(uuid: string) {
  // Local mirror of ctx.isOpen, updated via effect — gives useQuery's
  // `enabled` a value it can observe BEFORE we call useContextMenu on
  // this render.
  const [open, setOpen] = useState(false);
  const plotsQ = useQuery({
    queryKey:  ["sweep", uuid, "named-plots"] as const,
    queryFn:   () => api.sweepNamedPlots(uuid),
    enabled:   open,
    staleTime: 30_000,
  });
  const items = sweepMenuItems(
    uuid,
    plotsQ.data?.map((p) => ({
      uuid:      p.uuid,
      name:      p.name,
      plot_type: (p.config as { plot_type?: string | null } | null)?.plot_type ?? null,
    })),
    open && plotsQ.isLoading,
  );
  const ctx = useContextMenu(items);
  useEffect(() => { setOpen(ctx.isOpen); }, [ctx.isOpen]);
  return ctx;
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
  const ctx = useSweepContextMenu(uuid);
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
