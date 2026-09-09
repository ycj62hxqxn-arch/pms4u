import { promises as fs } from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";
export const dynamic = "force-dynamic";
export async function GET() {
  const statePath = path.join(process.cwd(), "data", "gxe_telemetry_bridge_state.json");
  let state: unknown = null;
  try { state = JSON.parse(await fs.readFile(statePath, "utf8")); } catch { state = null; }
  return NextResponse.json({ status: "ok", service: "gxe-runtime-telemetry-bridge", generatedAt: new Date().toISOString(), state });
}
