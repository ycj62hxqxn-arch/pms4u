import { NextResponse } from "next/server";
import { getRuntimeSummary, listExecutionReceipts } from "@/lib/gxe";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export async function GET() {
  const receipts = await listExecutionReceipts();
  return NextResponse.json({ ok: true, summary: await getRuntimeSummary(), recentReceipts: receipts.slice(-20).reverse() });
}
