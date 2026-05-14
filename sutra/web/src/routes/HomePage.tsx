import { Link } from "@tanstack/react-router";
import { useCatalogueSummary } from "@/lib/queries";
import { StatusBar } from "@/components/StatusBar";
import type { CatalogueSummary } from "@/lib/api";

type SweepInfo = CatalogueSummary["sweeps"][number];
type StudyInfo  = CatalogueSummary["studies"][number];

export function HomePage() {
  const { data, isLoading, error } = useCatalogueSummary();

  if (isLoading) {
    return (
      <div className="eyebrow text-ink-fade py-12">loading catalogue…</div>
    );
  }
  if (error || !data) {
    return (
      <div className="border border-rule p-6 mono text-sm text-ink">
        Could not load /api/catalogue/summary.
        {error instanceof Error && (
          <div className="mt-2 text-ink-fade">{error.message}</div>
        )}
      </div>
    );
  }

  const { catalogue, sweeps, studies, sweep_studies, stale } = data;
  const totalRuns = sweeps.reduce((acc, s) => acc + s.n_runs, 0);

  // Sweeps not in any study
  const sweepIdsInStudy = new Set(
    studies.flatMap((s) => s.sweep_uuids ?? []),
  );
  const unstudied = sweeps.filter((s) => !sweepIdsInStudy.has(s.uuid));

  return (
    <div className="space-y-16">
      {/* ── Masthead ─────────────────────────────────────────────── */}
      <section className="grid grid-cols-12 gap-8 items-end pb-10 border-b border-rule">
        <div className="col-span-9">
          <div className="eyebrow mb-3">catalogue</div>
          <h1 className="serif text-[3.25rem] leading-[0.95] tracking-tightest font-semibold text-ink">
            {catalogue?.name ?? "—"}
          </h1>
          {catalogue?.description && (
            <p className="mt-4 text-ink-soft text-[15px] leading-relaxed max-w-2xl">
              {catalogue.description}
            </p>
          )}
        </div>
        <div className="col-span-3 grid grid-cols-2 gap-y-3 gap-x-6 mono text-[12px] tabular">
          <Stat label="sweeps" value={sweeps.length} />
          <Stat label="studies" value={studies.length} />
          <Stat label="runs" value={totalRuns} />
          <Stat label="stale" value={stale.total} accent={stale.total > 0} />
        </div>
      </section>

      {/* ── Studies ──────────────────────────────────────────────── */}
      {studies.length > 0 && (
        <section>
          <SectionHeader
            kicker="i"
            title="Studies"
            count={studies.length}
            note="Grouped sweeps with cross-sweep observable rollup."
          />
          <ul className="border-t border-rule">
            {studies.map((study) => (
              <StudyRow
                key={study.uuid}
                study={study}
                sweepLookup={Object.fromEntries(sweeps.map((s) => [s.uuid, s]))}
              />
            ))}
          </ul>
        </section>
      )}

      {/* ── Unstudied sweeps ─────────────────────────────────────── */}
      {unstudied.length > 0 && (
        <section>
          <SectionHeader
            kicker={studies.length > 0 ? "ii" : "i"}
            title={studies.length > 0 ? "Unstudied sweeps" : "Sweeps"}
            count={unstudied.length}
            note={
              studies.length > 0
                ? "Sweeps not yet attached to any study."
                : "All sweeps in this catalogue."
            }
          />
          <ul className="border-t border-rule">
            {unstudied.map((sweep) => (
              <SweepRow
                key={sweep.uuid}
                sweep={sweep}
                studyUuids={sweep_studies?.[sweep.id] ?? []}
              />
            ))}
          </ul>
        </section>
      )}

      {sweeps.length === 0 && (
        <section className="py-20 text-center">
          <div className="eyebrow text-ink-fade mb-3">no sweeps yet</div>
          <p className="serif italic text-ink-soft">
            Create a sweep via the Python SDK to populate this catalogue.
          </p>
          <pre className="mono text-[12px] text-ink-fade mt-6 inline-block text-left">
            cat = Catalogue.open(".")
            <br />
            sweep = cat.create_sweep(...)
          </pre>
        </section>
      )}
    </div>
  );
}

function Stat({
  label,
  value,
  accent = false,
}: {
  label: string;
  value: number;
  accent?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="eyebrow text-ink-fade">{label}</span>
      <span
        className={
          "text-[20px] font-medium tabular leading-none " +
          (accent ? "text-accent" : "text-ink")
        }
      >
        {value}
      </span>
    </div>
  );
}

function SectionHeader({
  kicker,
  title,
  count,
  note,
}: {
  kicker: string;
  title: string;
  count: number;
  note?: string;
}) {
  return (
    <div className="flex items-baseline gap-6 mb-4">
      <span className="serif italic text-accent text-[1.4rem] font-medium tabular w-6 text-right">
        {kicker}.
      </span>
      <h2 className="serif text-[1.45rem] tracking-tight font-semibold text-ink">
        {title}
      </h2>
      <span className="mono text-[11px] text-ink-fade tabular">[{count}]</span>
      {note && (
        <span className="text-[13px] text-ink-soft ml-auto italic">{note}</span>
      )}
    </div>
  );
}

function StudyRow({
  study,
  sweepLookup,
}: {
  study: StudyInfo;
  sweepLookup: Record<string, SweepInfo>;
}) {
  const memberSweeps = (study.sweep_uuids ?? [])
    .map((u) => sweepLookup[u])
    .filter(Boolean);
  const agg = memberSweeps.reduce<Record<string, number>>((acc, sw) => {
    for (const [k, v] of Object.entries(sw.status_counts ?? {})) {
      acc[k] = (acc[k] ?? 0) + (v as number);
    }
    return acc;
  }, {});

  return (
    <li className="border-b border-rule">
      <div className="grid grid-cols-12 gap-6 py-5 group hover:bg-paper-2/60 transition-colors">
        <div className="col-span-7 px-4">
          <div className="flex items-baseline gap-3">
            <h3 className="serif text-[1.05rem] font-semibold text-ink leading-snug">
              {study.name}
            </h3>
            <span className="mono text-[10.5px] text-ink-fade">{study.uuid}</span>
          </div>
          {study.description && (
            <p className="text-[13px] text-ink-soft mt-1 max-w-[60ch] leading-snug">
              {study.description}
            </p>
          )}
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 mono text-[11px] text-ink-fade tabular">
            {memberSweeps.map((sw) => (
              <Link
                key={sw.uuid}
                to="/sweeps/$sweepId"
                params={{ sweepId: String(sw.id) }}
                className="hover:text-accent transition-colors"
              >
                {sw.name}{" "}
                <span className="text-ink-fade/60">({sw.n_runs})</span>
              </Link>
            ))}
          </div>
        </div>
        <div className="col-span-3 px-2 flex flex-col justify-center">
          <StatusBar counts={agg} showNumbers />
        </div>
        <div className="col-span-2 px-4 flex items-center justify-end mono text-[12px] tabular text-ink-soft">
          <span>
            <span className="text-ink font-medium">{study.n_runs}</span>
            <span className="text-ink-fade"> / {study.n_sweeps} sw</span>
          </span>
        </div>
      </div>
    </li>
  );
}

function SweepRow({
  sweep,
  studyUuids,
}: {
  sweep: SweepInfo;
  studyUuids: string[];
}) {
  return (
    <li className="border-b border-rule">
      <Link
        to="/sweeps/$sweepId"
        params={{ sweepId: String(sweep.id) }}
        className="grid grid-cols-12 gap-6 py-4 group hover:bg-paper-2/60 transition-colors"
      >
        <div className="col-span-6 px-4">
          <div className="flex items-baseline gap-3">
            <h3 className="serif text-[1.05rem] font-medium text-ink leading-snug group-hover:text-accent transition-colors">
              {sweep.name}
            </h3>
            <span className="mono text-[10.5px] text-ink-fade truncate">
              {sweep.uuid}
            </span>
          </div>
          {sweep.description && (
            <p className="text-[12.5px] text-ink-soft mt-1 max-w-[55ch] leading-snug">
              {sweep.description}
            </p>
          )}
          {studyUuids.length > 0 && (
            <div className="mono text-[10px] uppercase tracking-wider text-ink-fade mt-1">
              in {studyUuids.length} stud{studyUuids.length === 1 ? "y" : "ies"}
            </div>
          )}
        </div>
        <div className="col-span-3 px-2 flex flex-col justify-center gap-1.5">
          <div className="mono text-[10.5px] text-ink-fade tabular">
            {sweep.parameter_keys.length > 0
              ? sweep.parameter_keys.join(" × ")
              : "(no parameters)"}
          </div>
        </div>
        <div className="col-span-2 px-2 flex items-center">
          <StatusBar counts={sweep.status_counts ?? {}} className="w-full" />
        </div>
        <div className="col-span-1 px-2 flex items-center justify-end mono text-[12.5px] tabular text-ink font-medium">
          {sweep.n_runs}
        </div>
      </Link>
    </li>
  );
}
