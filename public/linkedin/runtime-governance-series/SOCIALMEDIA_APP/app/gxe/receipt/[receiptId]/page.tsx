import Link from "next/link";
import { notFound } from "next/navigation";
import { findExecutionReceipt, verifyReceiptHash } from "@/lib/gxe";
export const dynamic = "force-dynamic";
export default async function GxeReceiptPage({ params }: { params: Promise<{ receiptId: string }> }) {
  const { receiptId } = await params;
  const receipt = await findExecutionReceipt(receiptId);
  if (!receipt) notFound();
  return <main className="min-h-screen bg-[#0f0f11] px-4 py-8 text-white"><div className="mx-auto max-w-5xl space-y-5">
    <header><p className="text-xs uppercase tracking-[0.18em] text-amber-300">GXE Execution Receipt</p><h1 className="mt-2 text-3xl font-bold">{receipt.decision.decision}: {receipt.request.action.type}</h1><p className="mt-2 font-mono text-xs text-zinc-600">{receipt.receiptId}</p></header>
    <div className="rounded-xl border border-white/10 bg-[#17171b] p-4 text-sm">Integrity: <strong className={verifyReceiptHash(receipt) ? "text-emerald-300" : "text-rose-300"}>{verifyReceiptHash(receipt) ? "VALID" : "INVALID"}</strong></div>
    <section className="rounded-xl border border-white/10 bg-[#17171b] p-5"><h2 className="font-semibold text-amber-300">Decision reasons</h2><div className="mt-4 space-y-3">{receipt.decision.reasons.map((reason) => <div key={reason.code} className="rounded-lg border border-white/5 bg-black/20 p-3"><p className="text-xs font-bold">{reason.code}</p><p className="mt-1 text-sm text-zinc-400">{reason.message}</p></div>)}</div></section>
    <pre className="overflow-auto rounded-xl border border-white/10 bg-[#17171b] p-5 text-[11px] text-zinc-500">{JSON.stringify(receipt, null, 2)}</pre>
    <div className="flex flex-wrap gap-4 text-sm"><Link href="/gxe/runtime" className="text-amber-400">← Runtime</Link>{receipt.request.context.kgeTraceId ? <Link href={`/kge/trace/${encodeURIComponent(receipt.request.context.kgeTraceId)}`} className="text-violet-400">KGE trace →</Link> : null}{receipt.request.context.constitutionalReceiptId ? <Link href={`/constitutional/receipt/${encodeURIComponent(receipt.request.context.constitutionalReceiptId)}`} className="text-emerald-400">Constitutional receipt →</Link> : null}</div>
  </div></main>;
}
