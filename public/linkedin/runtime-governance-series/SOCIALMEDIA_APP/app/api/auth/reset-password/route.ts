import { NextResponse } from "next/server";
import { z } from "zod";
import { consumePasswordResetToken } from "@/lib/auth";

const schema = z.object({
  token: z.string().trim().min(20),
  password: z.string().min(8).max(100),
});

export async function POST(request: Request) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = schema.safeParse(body);

    if (!parsed.success) {
      return NextResponse.json(
        {
          message:
            "Invalid password reset request.",
        },
        { status: 400 },
      );
    }

    const user = await consumePasswordResetToken(
      parsed.data.token,
      parsed.data.password,
    );

    if (!user) {
      return NextResponse.json(
        {
          message:
            "Password reset link is invalid or expired.",
        },
        { status: 400 },
      );
    }

    return NextResponse.json(
      {
        message:
          "Password updated successfully. You can now sign in.",
      },
      { status: 200 },
    );
  } catch (error) {
    console.error(
      "[AUTH] reset-password exception:",
      error,
    );

    return NextResponse.json(
      { message: "Server error." },
      { status: 500 },
    );
  }
}
