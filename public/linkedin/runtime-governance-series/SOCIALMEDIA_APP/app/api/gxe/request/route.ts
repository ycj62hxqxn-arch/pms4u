import { NextResponse } from "next/server";
import { submitExecutionRequest } from "@/lib/gxe";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export async function POST(request: Request) {
  try {
    const body = await request.json();
    if (!body?.action || !body?.context) return NextResponse.json({ ok: false, error: "action and context are required." }, { status: 400 });
    const receipt = await submitExecutionRequest(body);
    return NextResponse.json({ ok: true, receipt }, { status: receipt.decision.decision === "STOP" ? 403 : 201 });
  } catch (error) {
    return NextResponse.json({ ok: false, error: error instanceof Error ? error.message : "Execution failed." }, { status: 500 });
  }
}
