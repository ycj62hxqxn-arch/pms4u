import { NextResponse } from "next/server";
import { findExecutionReceipt, verifyReceiptHash } from "@/lib/gxe";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export async function GET(_request: Request, context: { params: Promise<{ receiptId: string }> }) {
  const { receiptId } = await context.params;
  const receipt = await findExecutionReceipt(receiptId);
  if (!receipt) return NextResponse.json({ ok: false, error: "Execution receipt not found." }, { status: 404 });
  return NextResponse.json({ ok: true, receipt, integrityValid: verifyReceiptHash(receipt) });
}
