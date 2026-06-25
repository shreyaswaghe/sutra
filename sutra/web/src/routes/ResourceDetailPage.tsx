import { Link, useParams } from "@tanstack/react-router";
import { useResourceDetail } from "@/lib/queries";
import { CopyButton } from "@/components/CopyButton";
import type { ArtifactEdgeRow, ArtifactKind } from "@/lib/api";
import { cn } from "@/lib/utils";
import { PlotLink, ResourceLink, RunLink } from "@/components/ArtifactLink";

/**
 * Resource Detail page.
 *
 * Resources don't have their own time series, status, or runs the way a Run
 * does — they're inert content-addressed blobs. So this page is mostly a
 * lineage view: who produced this resource, and what observables / runs
 * downstream consumed it. Plus the basic metadata (size, hash, mime) and
 * an inline download.
 */
export function ResourceDetailPage() {
  const { resourceUuid } = useParams({ from: "/resources/$resourceUuid" });
  const { data, isLoading, error } = useResourceDetail(resourceUuid);

  if (isLoading) {
    return <div className="eyebrow text-ink-fade py-12">loading resource…</div>;
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm">
        Could not load resource {resourceUuid}.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const { resource, producing_run, lineage_up, lineage_down } = data;

  return (
    <div className="space-y-6">
      <Header
        resourceUuid={resource.uuid}
        name={resource.name}
        resourceType={resource.resource_type}
        fileSize={resource.file_size}
        fileHash={resource.file_hash}
        mimeType={resource.mime_type}
        createdAt={resource.created_at}
        stored={resource.stored}
        producingRunUuid={producing_run?.uuid ?? null}
        path={(resource as { path?: string | null }).path ?? null}
      />

      <section>
        <SectionHeader title="Metadata" />
        <MetaTable
          resourceUuid={resource.uuid}
          relPath={resource.rel_path}
          metadata={resource.metadata}
        />
      </section>

      <section>
        <SectionHeader
          title="Lineage"
          count={lineage_up.length + lineage_down.length}
        />
        <LineagePanel up={lineage_up} down={lineage_down} />
      </section>
    </div>
  );
}

// ─── Header ──────────────────────────────────────────────────────────────────

function Header({
  resourceUuid,
  name,
  resourceType,
  fileSize,
  fileHash,
  mimeType,
  createdAt,
  stored,
  producingRunUuid,
  path,
}: {
  resourceUuid: string;
  name: string;
  resourceType: string;
  fileSize: number;
  fileHash: string;
  mimeType: string | null;
  createdAt: string;
  stored: boolean;
  producingRunUuid: string | null;
  path: string | null;
}) {
  return (
    <section className="space-y-2 pb-3 border-b border-rule">
      <div className="flex items-baseline gap-2 eyebrow flex-wrap">
        <Link to="/" className="hover:text-accent transition-colors">
          sweeps
        </Link>
        <span className="text-ink-fade">/</span>
        <span className="text-ink-soft">resources</span>
        <span className="text-ink-fade">/</span>
        <span className="text-ink">{name}</span>
      </div>
      <div className="flex items-baseline gap-x-5 gap-y-2 flex-wrap">
        <h1 className="serif text-[1.5rem] leading-none tracking-tight font-semibold text-ink">
          {name}
        </h1>
        <CopyButton
          text={resourceUuid}
          label="resource UUID"
          className="mono text-[11.5px] text-ink-fade tabular hover:text-accent leading-none"
        >
          <span>{resourceUuid}</span>
        </CopyButton>
        <span className="mono text-[10.5px] uppercase tracking-wider text-ink-soft">
          {resourceType}
        </span>
        <span className="mono text-[11.5px] tabular text-ink-soft">
          {fmtBytes(fileSize)}
        </span>
        {mimeType && (
          <span className="mono text-[11.5px] text-ink-fade">{mimeType}</span>
        )}
        <span
          className={cn(
            "mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 border leading-tight",
            stored
              ? "text-ink-soft border-rule"
              : "text-accent border-accent/30 bg-accent-tint",
          )}
          title={stored ? "Bytes are in the content-addressed store" : "Resource is a reference; bytes not stored locally"}
        >
          {stored ? "stored" : "ref"}
        </span>
        <span className="mono text-[10px] text-ink-fade tabular">
          sha256:{fileHash.slice(0, 12)}…
        </span>
        {producingRunUuid && (
          <RunLink
            uuid={producingRunUuid}
            className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
          >
            ↑ producing run
          </RunLink>
        )}
        <a
          href={`/api/resources/${resourceUuid}/download`}
          className="ml-auto mono text-[11px] uppercase tracking-wider border border-rule h-7 px-2.5 inline-flex items-center text-ink-soft hover:text-ink hover:border-ink-soft transition-colors"
          download
          title="Download the raw bytes"
        >
          download
        </a>
        <a
          href={`/api/resources/${resourceUuid}/download?inline=true`}
          target="_blank"
          rel="noreferrer"
          className="mono text-[11px] uppercase tracking-wider text-ink-fade hover:text-accent transition-colors"
        >
          open ↗
        </a>
      </div>
      <div className="eyebrow text-ink-fade">
        created {new Date(createdAt).toLocaleString()}
      </div>
      {path && (
        <div className="flex items-baseline gap-2 mono text-[11px] text-ink-fade tabular">
          <span className="uppercase tracking-wider">path</span>
          <CopyButton
            text={path}
            label="filesystem path"
            className="text-ink-soft hover:text-accent transition-colors break-all"
          >
            <span>{path}</span>
          </CopyButton>
        </div>
      )}
    </section>
  );
}

// ─── Metadata table ──────────────────────────────────────────────────────────

function MetaTable({
  resourceUuid,
  relPath,
  metadata,
}: {
  resourceUuid: string;
  relPath: string;
  metadata: Record<string, unknown>;
}) {
  const metaEntries = Object.entries(metadata ?? {});
  return (
    <div className="border border-rule">
      <table className="w-full border-collapse">
        <tbody>
          <KVRow k="uuid" v={resourceUuid} mono />
          <KVRow k="rel_path" v={relPath} mono />
          {metaEntries.length === 0 ? (
            <tr>
              <td className="px-3 py-1.5 mono text-[11.5px] text-ink-fade w-1/3">
                metadata
              </td>
              <td className="px-3 py-1.5 text-[12px] text-ink-fade italic">
                (none)
              </td>
            </tr>
          ) : (
            metaEntries.map(([k, v]) => (
              <KVRow key={k} k={k} v={JSON.stringify(v)} mono />
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}

function KVRow({
  k,
  v,
  mono,
}: {
  k: string;
  v: string;
  mono?: boolean;
}) {
  return (
    <tr className="border-b border-rule last:border-b-0">
      <td className="px-3 py-1.5 mono text-[11.5px] text-ink-soft w-1/3 align-top">
        {k}
      </td>
      <td
        className={cn(
          "px-3 py-1.5 text-[12px] text-ink",
          mono && "mono tabular",
        )}
      >
        {v}
      </td>
    </tr>
  );
}

// ─── Lineage ─────────────────────────────────────────────────────────────────

const KIND_BADGE: Record<ArtifactKind, { label: string; cls: string }> = {
  run: { label: "run", cls: "text-ink bg-paper-2 border-rule" },
  resource: { label: "res", cls: "text-ink bg-paper-2 border-rule" },
  observable_value: { label: "obs", cls: "text-ink bg-paper-2 border-rule" },
  named_plot: { label: "plot", cls: "text-accent bg-accent-tint border-accent/30" },
};

function LineagePanel({
  up,
  down,
}: {
  up: ArtifactEdgeRow[];
  down: ArtifactEdgeRow[];
}) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      <LineageColumn
        title="upstream"
        edges={up}
        empty="No upstream edges. This resource was created without explicit provenance."
      />
      <LineageColumn
        title="downstream"
        edges={down}
        empty="No artifacts depend on this resource yet."
      />
    </div>
  );
}

function LineageColumn({
  title,
  edges,
  empty,
}: {
  title: string;
  edges: ArtifactEdgeRow[];
  empty: string;
}) {
  return (
    <div className="border border-rule">
      <div className="flex items-baseline gap-2 px-3 py-1.5 border-b border-rule bg-paper-2/40">
        <span className="eyebrow text-ink-soft">{title}</span>
        <span className="mono text-[10.5px] text-ink-fade tabular">
          [{edges.length}]
        </span>
      </div>
      {edges.length === 0 ? (
        <div className="px-3 py-3 text-[12px] text-ink-fade italic">
          {empty}
        </div>
      ) : (
        <ul>
          {edges.map((e) => (
            <EdgeRow key={e.id} edge={e} />
          ))}
        </ul>
      )}
    </div>
  );
}

function EdgeRow({ edge }: { edge: ArtifactEdgeRow }) {
  const badge = KIND_BADGE[edge.other_kind];
  const name = edge.other_name ?? `${edge.other_kind}#${edge.id}`;
  const inner = (
    <span
      className={cn(
        "serif text-[13px] font-medium leading-tight",
        edge.other_uuid && edge.other_kind === "named_plot"
          ? "text-accent hover:text-ink"
          : edge.other_uuid
            ? "text-ink hover:text-accent"
            : "text-ink",
      )}
    >
      {name}
    </span>
  );
  const linked =
    edge.other_uuid && edge.other_kind === "run" ? (
      <RunLink uuid={edge.other_uuid}>{inner}</RunLink>
    ) : edge.other_uuid && edge.other_kind === "named_plot" ? (
      <PlotLink uuid={edge.other_uuid}>{inner}</PlotLink>
    ) : edge.other_uuid && edge.other_kind === "resource" ? (
      <ResourceLink uuid={edge.other_uuid} path={edge.other_path}>{inner}</ResourceLink>
    ) : (
      inner
    );
  return (
    <li className="px-3 py-1.5 border-b border-rule last:border-b-0 flex items-baseline gap-2.5">
      <span
        className={cn(
          "mono text-[9.5px] uppercase tracking-wider px-1 py-0.5 border leading-none",
          badge.cls,
        )}
      >
        {badge.label}
      </span>
      <span className="mono text-[10px] uppercase tracking-wider text-ink-fade">
        {edge.relation}
      </span>
      {linked}
      {edge.name && edge.name !== name && (
        <span className="mono text-[11px] text-ink-fade">· {edge.name}</span>
      )}
      {edge.role && (
        <span className="ml-auto mono text-[10px] uppercase tracking-wider text-ink-fade">
          {edge.role}
        </span>
      )}
    </li>
  );
}

// ─── Shared section header ────────────────────────────────────────────────────

function SectionHeader({ title, count }: { title: string; count?: number }) {
  return (
    <header className="flex items-baseline gap-2.5 mb-2 pb-1 border-b border-rule">
      <h2 className="mono text-[10.5px] uppercase tracking-[0.14em] font-semibold text-ink">
        {title}
      </h2>
      {count !== undefined && (
        <span className="mono text-[10.5px] text-ink-fade tabular">
          [{count}]
        </span>
      )}
    </header>
  );
}

function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}
