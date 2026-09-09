
import { NextResponse } from "next/server";
import { readTelemetryEvents, summarizeTelemetry } from "@/lib/gxe/telemetry";

export const dynamic = "force-dynamic";

export async function GET() {
  const events = await readTelemetryEvents(500);
  return NextResponse.json({
    status: "ok",
    service: "gxe-telemetry",
    ...summarizeTelemetry(events),
  });
}
