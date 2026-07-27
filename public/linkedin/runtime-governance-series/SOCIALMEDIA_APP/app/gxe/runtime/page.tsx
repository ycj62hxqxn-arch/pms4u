import Link from "next/link";
import { getRuntimeSummary, listExecutionReceipts } from "@/lib/gxe";
export const dynamic = "force-dynamic";
export default async function GxeRuntimePage() {
  const [summary, receipts] = await Promise.all([getRuntimeSummary(), listExecutionReceipts()]);
  return <main className="min-h-screen bg-[#0f0f11] px-4 py-8 text-white"><div className="mx-auto max-w-7xl space-y-6">
    <header><p className="text-xs font-semibold uppercase tracking-[0.18em] text-amber-300">Governance Execution Engine</p><h1 className="mt-2 text-3xl font-bold">GXE Runtime</h1><p className="mt-2 text-sm text-zinc-500">Governed requests, deterministic decisions, receipts, and audit evidence.</p></header>
    <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{Object.entries(summary).map(([label,value]) => <div key={label} className="rounded-2xl border border-white/10 bg-[#17171b] p-4"><p className="text-[10px] uppercase text-zinc-600">{label}</p><p className="mt-2 font-mono text-xl">{String(value)}</p></div>)}</section>
    <section className="overflow-hidden rounded-2xl border border-white/10 bg-[#17171b]"><div className="border-b border-white/10 px-5 py-4"><h2 className="font-semibold">Execution receipts</h2></div>{receipts.length === 0 ? <div className="p-8 text-sm text-zinc-600">No GXE receipts yet.</div> : <div className="divide-y divide-white/5">{[...receipts].reverse().map((receipt) => <Link key={receipt.receiptId} href={`/gxe/receipt/${encodeURIComponent(receipt.receiptId)}`} className="grid gap-3 px-5 py-4 hover:bg-white/[0.03] md:grid-cols-[120px_1fr_170px]"><span className="font-bold text-amber-300">{receipt.decision.decision}</span><div><p>{receipt.request.action.type}</p><p className="text-xs text-zinc-500">{receipt.request.action.target}</p></div><div className="text-xs text-zinc-600 md:text-right">{receipt.result.status}</div></Link>)}</div>}</section>
    <div className="flex gap-4 text-sm"><Link href="/feed" className="text-violet-400">← Feed</Link><Link href="/api/gxe/runtime" className="text-sky-400">Runtime API →</Link></div>
  </div></main>;
}
