import { NextResponse } from "next/server";

import { getGxeObservatorySnapshot } from "@/lib/gxe/observatory";

export const dynamic = "force-dynamic";

export async function GET(): Promise<NextResponse> {
  try {
    const snapshot = await getGxeObservatorySnapshot();
    return NextResponse.json(snapshot, {
      headers: {
        "Cache-Control": "no-store",
      },
    });
  } catch (error) {
    return NextResponse.json(
      {
        error: "OBSERVATORY_UNAVAILABLE",
        message:
          error instanceof Error
            ? error.message
            : "Unable to build GXE observatory snapshot.",
      },
      { status: 500 },
    );
  }
}
