import { NextResponse } from "next/server";

import {
  listSimulationReceipts,
  riskSummary,
} from "@/lib/gxe/risk";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  return NextResponse.json({
    ok: true,
    summary: await riskSummary(),
    simulations: (await listSimulationReceipts()).slice(-25).reverse(),
  });
}
