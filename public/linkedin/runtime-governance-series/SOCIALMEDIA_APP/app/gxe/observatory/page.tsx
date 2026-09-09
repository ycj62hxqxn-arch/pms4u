import Link from "next/link";

import { getGxeObservatorySnapshot } from "@/lib/gxe/observatory";

export const dynamic = "force-dynamic";

function totalFor(
  values: Record<string, number>,
  keys: string[],
): number {
  return keys.reduce((total, key) => total + (values[key] ?? 0), 0);
}

function displayTimestamp(value: string | null): string {
  if (!value) return "No activity recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleString("en-GB", {
        dateStyle: "medium",
        timeStyle: "short",
      });
}

export default async function GxeObservatoryPage() {
  const snapshot = await getGxeObservatorySnapshot();
  const { summary } = snapshot;

  const admitted = totalFor(summary.decisions, ["GO", "ALLOW", "ADMIT"]);
  const stopped = totalFor(summary.decisions, ["STOP", "DENY", "REJECT"]);
  const held = totalFor(summary.decisions, ["HOLD", "ESCALATE"]);

  return (
    <main className="min-h-screen bg-zinc-950 px-5 py-10 text-zinc-100">
      <div className="mx-auto max-w-6xl space-y-8">
        <header className="space-y-3">
          <p className="text-sm font-semibold uppercase tracking-[0.24em] text-emerald-400">
            GXE Phase 4
          </p>
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h1 className="text-3xl font-semibold tracking-tight">
                Decision Observatory
              </h1>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-zinc-400">
                Runtime visibility across constitutional decisions, authority,
                simulation, risk and execution receipts.
              </p>
            </div>
            <nav className="flex gap-3 text-sm">
              <Link
                href="/gxe/runtime"
                className="rounded-lg border border-zinc-700 px-3 py-2 hover:border-zinc-500"
              >
                Runtime
              </Link>
              <Link
                href="/gxe/governance"
                className="rounded-lg border border-zinc-700 px-3 py-2 hover:border-zinc-500"
              >
                Governance
              </Link>
              <Link
                href="/gxe/risk"
                className="rounded-lg border border-zinc-700 px-3 py-2 hover:border-zinc-500"
              >
                Risk
              </Link>
            </nav>
          </div>
        </header>

        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[
            ["Records", summary.totalRecords],
            ["Admitted", admitted],
            ["Stopped", stopped],
            ["Held / Escalated", held],
          ].map(([label, value]) => (
            <article
              key={String(label)}
              className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5"
            >
              <p className="text-xs uppercase tracking-wider text-zinc-500">
                {label}
              </p>
              <p className="mt-3 text-3xl font-semibold">{value}</p>
            </article>
          ))}
        </section>

        <section className="grid gap-5 lg:grid-cols-3">
          <article className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5">
            <h2 className="font-medium">Risk posture</h2>
            <p className="mt-4 text-3xl font-semibold">
              {summary.averageRiskScore ?? "—"}
            </p>
            <p className="mt-1 text-sm text-zinc-500">Average recorded score</p>
            <div className="mt-5 space-y-2 text-sm">
              {Object.entries(summary.riskBands).length === 0 ? (
                <p className="text-zinc-500">No risk bands recorded yet.</p>
              ) : (
                Object.entries(summary.riskBands).map(([band, count]) => (
                  <div key={band} className="flex justify-between">
                    <span className="text-zinc-400">{band}</span>
                    <span>{count}</span>
                  </div>
                ))
              )}
            </div>
          </article>

          <article className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5 lg:col-span-2">
            <h2 className="font-medium">Evidence sources</h2>
            <div className="mt-4 divide-y divide-zinc-800">
              {snapshot.sources.map((source) => (
                <div
                  key={source.file}
                  className="flex items-center justify-between gap-4 py-3 text-sm"
                >
                  <div>
                    <p className="font-medium">{source.name}</p>
                    <p className="text-zinc-500">{source.file}</p>
                  </div>
                  <span className="rounded-full border border-zinc-700 px-3 py-1">
                    {source.records}
                  </span>
                </div>
              ))}
            </div>
          </article>
        </section>

        <section className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-medium">Latest activity</h2>
            <p className="text-xs text-zinc-500">
              {displayTimestamp(summary.latestActivityAt)}
            </p>
          </div>

          <div className="mt-4 overflow-x-auto">
            {snapshot.recent.length === 0 ? (
              <p className="py-8 text-center text-sm text-zinc-500">
                No GXE records have been written yet.
              </p>
            ) : (
              <pre className="max-h-[34rem] overflow-auto rounded-xl bg-black/40 p-4 text-xs leading-6 text-zinc-300">
                {JSON.stringify(snapshot.recent, null, 2)}
              </pre>
            )}
          </div>
        </section>

        <footer className="text-xs text-zinc-600">
          Snapshot generated {displayTimestamp(snapshot.generatedAt)}.
        </footer>
      </div>
    </main>
  );
}
