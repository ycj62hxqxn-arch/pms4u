import { NextResponse } from "next/server";

import { checkDatabaseConnection } from "@/lib/db/client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  const database = await checkDatabaseConnection();

  if (!database) {
    return NextResponse.json(
      {
        status: "not_ready",
        service: "pulsenet",
        check: "readiness",
        dependencies: {
          postgres: "unavailable",
        },
        timestamp: new Date().toISOString(),
      },
      { status: 503 },
    );
  }

  return NextResponse.json(
    {
      status: "ready",
      service: "pulsenet",
      check: "readiness",
      dependencies: {
        postgres: "ok",
      },
      timestamp: new Date().toISOString(),
    },
    { status: 200 },
  );
}
