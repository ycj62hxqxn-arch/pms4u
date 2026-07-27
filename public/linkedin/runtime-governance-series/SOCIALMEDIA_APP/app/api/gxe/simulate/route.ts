import { NextResponse } from "next/server";
import { submitExecutionRequest } from "@/lib/gxe";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export async function POST(request: Request) {
  try {
    const body = await request.json();
    if (!body?.action || !body?.context) return NextResponse.json({ ok: false, error: "action and context are required." }, { status: 400 });
    const receipt = await submitExecutionRequest({ ...body, mode: "SIMULATION" });
    return NextResponse.json({ ok: true, receipt }, { status: 201 });
  } catch (error) {
    return NextResponse.json({ ok: false, error: error instanceof Error ? error.message : "Simulation failed." }, { status: 500 });
  }
}
