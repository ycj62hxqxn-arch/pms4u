import Link from "next/link";
import { governanceSummary } from "@/lib/gxe/governance";

export const dynamic = "force-dynamic";

export default async function GovernancePage() {
  const data = await governanceSummary();
  const cards = [
    ["Policies", data.policies.length],
    ["Authorities", data.authorities.length],
    ["Delegations", data.delegations.length],
    ["Approvals", data.approvals.length],
    ["Overrides", data.overrides.length],
  ];

  return (
    <main className="min-h-screen bg-[#0f0f11] px-4 py-8 text-white">
      <div className="mx-auto max-w-7xl space-y-6">
        <header>
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-amber-300">GXE Phase 2</p>
          <h1 className="mt-2 text-3xl font-bold">Policy & Authority Governance</h1>
          <p className="mt-2 text-sm text-zinc-500">Policies, authority, delegation, approvals, separation of duties and governed overrides.</p>
        </header>
        <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {cards.map(([label, count]) => (
            <div key={String(label)} className="rounded-2xl border border-white/[0.08] bg-[#17171b] p-4">
              <p className="text-[10px] uppercase text-zinc-600">{label}</p>
              <p className="mt-2 font-mono text-2xl text-zinc-200">{String(count)}</p>
            </div>
          ))}
        </section>
        <section className="rounded-2xl border border-white/[0.08] bg-[#17171b] p-5">
          <pre className="overflow-auto text-sm leading-7 text-zinc-400">{`Execution Request
→ Policy Registry
→ Authority Resolution
→ Delegation Validation
→ Separation of Duties
→ Approval Workflow
→ Override Governance
→ GXE Decision`}</pre>
        </section>
        <section className="rounded-2xl border border-white/[0.08] bg-[#17171b] p-5">
          <pre className="max-h-[600px] overflow-auto text-[10px] text-zinc-500">{JSON.stringify(data, null, 2)}</pre>
        </section>
        <Link href="/gxe/runtime" className="text-sm text-amber-400">← GXE runtime</Link>
      </div>
    </main>
  );
}
