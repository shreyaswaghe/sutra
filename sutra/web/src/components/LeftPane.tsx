import { Link, useRouterState } from "@tanstack/react-router";
import { useMemo } from "react";
import { useCatalogueSummary, useNamedPlots } from "@/lib/queries";
import { cn } from "@/lib/utils";

type RouteSearch = { study?: string | null };

/** Persistent left navigation. Three sections — sweeps, studies, pinned
 *  plots — with the current page highlighted. Bookmarked plots only;
 *  the full list is at /plots. */
export function LeftPane({ collapsed }: { collapsed: boolean }) {
  const path   = useRouterState({ select: (s) => s.location.pathname });
  // Tracks the home page's `?study=…` so the matching study row highlights.
  const search = useRouterState({ select: (s) => s.location.search }) as RouteSearch;
  const activeStudy = path === "/" ? (search.study ?? null) : null;
  const summary = useCatalogueSummary();
  const plotsQ = useNamedPlots();

  const sweeps  = summary.data?.sweeps ?? [];
  const studies = summary.data?.studies ?? [];
  const pinned  = useMemo(
    () => (plotsQ.data ?? []).filter((p) => p.bookmarked),
    [plotsQ.data],
  );

  // Sort sweeps by most recent (created_at desc), cap at 30 — the rest
  // live on the home page table.
  const recentSweeps = useMemo(
    () => [...sweeps]
      .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))
      .slice(0, 30),
    [sweeps],
  );

  if (collapsed) {
    // Render a thin rail with section icons (just letters for now —
    // ponytail: avoid an icon library until we have ≥3 use cases).
    return (
      <nav className="h-full flex flex-col border-r border-rule bg-paper-2/30 w-full overflow-hidden">
        <div className="flex flex-col items-center gap-3 py-3 mono text-[10px] uppercase tracking-wider text-ink-fade">
          <span title="Sweeps">SW</span>
          <span title="Studies">ST</span>
          <span title="Pinned plots">PN</span>
        </div>
      </nav>
    );
  }

  return (
    <nav className="h-full flex flex-col border-r border-rule bg-paper-2/30 overflow-y-auto">
      <Section title={`Sweeps · ${sweeps.length}`}>
        {recentSweeps.length === 0 ? (
          <Empty>no sweeps</Empty>
        ) : (
          recentSweeps.map((s) => (
            <NavRow
              key={s.uuid}
              to="/sweeps/$sweepUuid"
              params={{ sweepUuid: s.uuid }}
              active={path === `/sweeps/${s.uuid}`}
              meta={`${s.n_runs} run${s.n_runs === 1 ? "" : "s"}`}
            >
              {s.name}
            </NavRow>
          ))
        )}
        {sweeps.length > 30 && (
          <Link
            to="/"
            className="block px-3 py-1 mono text-[10.5px] text-ink-fade hover:text-ink"
          >
            … {sweeps.length - 30} more on home
          </Link>
        )}
      </Section>

      {studies.length > 0 && (
        <Section title={`Studies · ${studies.length}`}>
          {studies.map((st) => (
            <NavRow
              key={st.uuid}
              to="/"
              search={{ study: st.uuid }}
              meta={`${st.n_sweeps} sw`}
              active={activeStudy === st.uuid}
            >
              {st.name}
            </NavRow>
          ))}
        </Section>
      )}

      <Section title={`Pinned plots · ${pinned.length}`}>
        {pinned.length === 0 ? (
          <Empty>none pinned</Empty>
        ) : (
          pinned.map((p) => (
            <NavRow
              key={p.uuid}
              to="/plots/$plotId"
              params={{ plotId: p.uuid }}
              active={path === `/plots/${p.uuid}`}
            >
              {p.name}
            </NavRow>
          ))
        )}
        <Link
          to="/plots"
          className={cn(
            "block px-3 py-1 mono text-[10.5px] uppercase tracking-wider",
            path === "/plots"
              ? "text-accent"
              : "text-ink-fade hover:text-ink",
          )}
        >
          all plots →
        </Link>
      </Section>

      <Section title="Resources">
        <Link
          to="/resources"
          className={cn(
            "block px-3 py-1 mono text-[11.5px]",
            path.startsWith("/resources")
              ? "text-accent"
              : "text-ink-soft hover:text-ink",
          )}
        >
          Browse resources
        </Link>
      </Section>
    </nav>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-b border-rule last:border-b-0">
      <div className="px-3 pt-2 pb-1 eyebrow text-ink-fade">{title}</div>
      <div className="pb-1">{children}</div>
    </div>
  );
}

interface NavRowProps {
  to: string;
  params?: Record<string, string>;
  search?: Record<string, string | null>;
  active: boolean;
  meta?: string;
  children: React.ReactNode;
}

function NavRow({ to, params, search, active, meta, children }: NavRowProps) {
  return (
    <Link
      to={to}
      params={params as never}
      search={search as never}
      className={cn(
        "flex items-baseline gap-2 px-3 py-1 text-[12.5px] truncate transition-colors",
        active
          ? "bg-paper-2 text-ink"
          : "text-ink-soft hover:bg-paper-2/60 hover:text-ink",
      )}
      title={typeof children === "string" ? children : undefined}
    >
      <span className="flex-1 truncate">{children}</span>
      {meta && (
        <span className="mono text-[10.5px] text-ink-fade tabular">{meta}</span>
      )}
    </Link>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="px-3 py-1 mono text-[10.5px] text-ink-fade/70 italic">
      {children}
    </div>
  );
}
