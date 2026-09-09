import { NextRequest, NextResponse } from "next/server";
import { syncRuntimeTelemetry } from "@/lib/gxe/telemetry-bridge";
import { appendTelemetryEvent, readTelemetryEvents, summarizeTelemetry } from "@/lib/gxe/telemetry";
export const dynamic = "force-dynamic";
export async function GET(request: NextRequest) {
  const bridge = request.nextUrl.searchParams.get("sync") === "false" ? null : await syncRuntimeTelemetry();
  const events = await readTelemetryEvents(Number(request.nextUrl.searchParams.get("limit") ?? "100"));
  return NextResponse.json({ generatedAt: new Date().toISOString(), bridge, summary: summarizeTelemetry(events), events }, { headers: { "Cache-Control": "no-store" } });
}
export async function POST(request: NextRequest) {
  try {
    const body = (await request.json()) as Record<string, unknown>;
    if (typeof body.eventType !== "string" || typeof body.source !== "string") return NextResponse.json({ error: "eventType and source are required" }, { status: 400 });
    const event = await appendTelemetryEvent({
      eventType: body.eventType,
      source: body.source,
      decision: typeof body.decision === "string" ? body.decision : undefined,
      status: typeof body.status === "string" ? body.status : undefined,
      riskScore: typeof body.riskScore === "number" ? body.riskScore : undefined,
      receiptId: typeof body.receiptId === "string" ? body.receiptId : undefined,
      payload: body.payload && typeof body.payload === "object" && !Array.isArray(body.payload) ? body.payload as Record<string, unknown> : {},
    });
    return NextResponse.json(event, { status: 201 });
  } catch {
    return NextResponse.json({ error: "invalid telemetry event" }, { status: 400 });
  }
}
