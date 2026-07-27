import { NextResponse } from "next/server";

import { simulateExecution } from "@/lib/gxe/risk";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  try {
    const result = await simulateExecution(await request.json());
    return NextResponse.json({ ok: true, result }, { status: 201 });
  } catch (error) {
    return NextResponse.json(
      {
        ok: false,
        error:
          error instanceof Error
            ? error.message
            : "Risk simulation failed.",
      },
      { status: 400 },
    );
  }
}
