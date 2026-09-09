import { NextResponse } from "next/server";
import { syncRuntimeTelemetry } from "@/lib/gxe/telemetry-bridge";
export const dynamic = "force-dynamic";
export async function POST() {
  try {
    return NextResponse.json(await syncRuntimeTelemetry(), { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    return NextResponse.json({ error: "RUNTIME_TELEMETRY_SYNC_FAILED", message: error instanceof Error ? error.message : "Unable to synchronise runtime telemetry." }, { status: 500 });
  }
}
