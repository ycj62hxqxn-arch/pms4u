import Link from "next/link";

import {
  listSimulationReceipts,
  riskSummary,
} from "@/lib/gxe/risk";

export const dynamic = "force-dynamic";

export default async function RiskPage() {
  const [summary, simulations] = await Promise.all([
    riskSummary(),
    listSimulationReceipts(),
  ]);

  const cards = [
    ["Simulations", summary.total],
    ["Low", summary.low],
    ["Moderate", summary.moderate],
    ["High", summary.high],
    ["Critical", summary.critical],
    ["Stopped", summary.stopped],
    ["Escalated", summary.escalated],
    ["Integrity", summary.integrityValid ? "VALID" : "FAILED"],
  ];

  return (
    <main className="min-h-screen bg-[#0f0f11] px-4 py-8 text-white">
      <div className="mx-auto max-w-7xl space-y-6">
        <header>
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-amber-300">
            GXE Phase 3
          </p>
          <h1 className="mt-2 text-3xl font-bold">
            Simulation & Risk Engine
          </h1>
          <p className="mt-2 max-w-3xl text-sm text-zinc-500">
            Dry-run execution forecasting across financial, legal,
            compliance, operational, security and reputational risk.
          </p>
        </header>

        <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {cards.map(([label, value]) => (
            <div
              key={String(label)}
              className="rounded-2xl border border-white/[0.08] bg-[#17171b] p-4"
            >
              <p className="text-[10px] uppercase text-zinc-600">
                {label}
              </p>
              <p className="mt-2 font-mono text-2xl text-zinc-200">
                {String(value)}
              </p>
            </div>
          ))}
        </section>

        <section className="rounded-2xl border border-white/[0.08] bg-[#17171b] p-5">
          <pre className="overflow-auto text-sm leading-7 text-zinc-400">{`Execution Request
→ Governance Evaluation
→ Scenario Simulation
→ Domain Risk Assessment
→ Aggregate Risk Score
→ Predicted Outcome
→ Recommendation
→ Immutable Simulation Receipt`}</pre>
        </section>

        <section className="rounded-2xl border border-white/[0.08] bg-[#17171b] p-5">
          <h2 className="font-semibold">Latest simulations</h2>
          <pre className="mt-4 max-h-[650px] overflow-auto rounded-xl bg-black/30 p-4 text-[10px] leading-relaxed text-zinc-500">
            {JSON.stringify(simulations.slice(-20).reverse(), null, 2)}
          </pre>
        </section>

        <div className="flex gap-5 text-sm">
          <Link href="/gxe/governance" className="text-amber-400">
            ← Governance
          </Link>
          <Link href="/gxe/runtime" className="text-sky-400">
            Core runtime →
          </Link>
        </div>
      </div>
    </main>
  );
}
