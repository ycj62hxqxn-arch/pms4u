"use client";
import { useState } from "react";
import Link from "next/link";

type SyncResult = {
  scannedFiles: number;
  scannedRecords: number;
  emittedEvents: number;
  skippedRecords: number;
  malformedRecords: number;
  sources: Array<{ file: string; scanned: number; emitted: number; skipped: number; malformed: number }>;
};

export default function RuntimeTelemetryBridgePage() {
  const [result, setResult] = useState<SyncResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function runSync() {
    setRunning(true); setError(null);
    try {
      const response = await fetch("/api/gxe/telemetry/bridge/sync", { method: "POST" });
      const body = await response.json() as SyncResult & { message?: string };
      if (!response.ok) throw new Error(body.message ?? `HTTP ${response.status}`);
      setResult(body);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Bridge sync failed");
    } finally { setRunning(false); }
  }
  return <main className="min-h-screen bg-zinc-950 px-5 py-10 text-zinc-100"><div className="mx-auto max-w-6xl space-y-8">
    <header><p className="text-sm font-semibold uppercase tracking-[0.24em] text-violet-400">GXE Phase 6</p><div className="mt-2 flex flex-wrap items-end justify-between gap-4"><div><h1 className="text-3xl font-semibold">Runtime Telemetry Bridge</h1><p className="mt-2 max-w-2xl text-sm text-zinc-400">Converts runtime receipts, simulations, approvals, overrides, policies and execution records into deduplicated telemetry events.</p></div><nav className="flex gap-3 text-sm"><Link href="/gxe/telemetry" className="rounded-lg border border-zinc-700 px-3 py-2">Telemetry</Link><Link href="/gxe/observatory" className="rounded-lg border border-zinc-700 px-3 py-2">Observatory</Link></nav></div></header>
    <section className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6"><div className="flex flex-wrap items-center justify-between gap-4"><div><h2 className="font-medium">Synchronisation control</h2><p className="mt-1 text-sm text-zinc-500">Telemetry requests also run this bridge automatically.</p></div><button type="button" onClick={() => void runSync()} disabled={running} className="rounded-xl bg-violet-500 px-5 py-3 text-sm font-semibold disabled:opacity-50">{running ? "Synchronising…" : "Synchronise now"}</button></div>{error ? <p className="mt-5 rounded-xl border border-red-900 bg-red-950/40 p-4 text-sm text-red-300">{error}</p> : null}</section>
    <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">{[["Files",result?.scannedFiles??0],["Records",result?.scannedRecords??0],["Emitted",result?.emittedEvents??0],["Deduplicated",result?.skippedRecords??0],["Malformed",result?.malformedRecords??0]].map(([label,value]) => <article key={String(label)} className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5"><p className="text-xs uppercase tracking-wider text-zinc-500">{label}</p><p className="mt-3 text-3xl font-semibold">{value}</p></article>)}</section>
    <section className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5"><h2 className="font-medium">Source reconciliation</h2>{!result ? <p className="py-10 text-center text-sm text-zinc-500">Run the bridge to inspect persisted runtime sources.</p> : <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[680px] text-left text-sm"><thead className="text-xs uppercase text-zinc-500"><tr><th className="pb-3">Source</th><th>Scanned</th><th>Emitted</th><th>Skipped</th><th>Malformed</th></tr></thead><tbody className="divide-y divide-zinc-800">{result.sources.map((source) => <tr key={source.file}><td className="py-3 font-medium">{source.file}</td><td>{source.scanned}</td><td>{source.emitted}</td><td>{source.skipped}</td><td>{source.malformed}</td></tr>)}</tbody></table></div>}</section>
  </div></main>;
}
