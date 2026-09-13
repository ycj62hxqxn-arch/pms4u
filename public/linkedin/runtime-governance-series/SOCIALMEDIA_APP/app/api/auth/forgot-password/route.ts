import { randomUUID } from "node:crypto";
import { NextResponse } from "next/server";
import { z } from "zod";
import { issuePasswordResetToken } from "@/lib/auth";
import { sendPasswordResetEmail } from "@/lib/mailer";

const schema = z.object({
  email: z.string().trim().toLowerCase().email(),
});

const genericMessage =
  "If an eligible account exists for this email, password recovery instructions have been sent.";

function canExposeResetLink() {
  return process.env.NODE_ENV !== "production";
}

export async function POST(request: Request) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = schema.safeParse(body);

    /*
     * Intentionally return the same response for invalid,
     * unknown and ineligible addresses.
     * This prevents account enumeration.
     */
    if (!parsed.success) {
      return NextResponse.json(
        { message: genericMessage },
        { status: 200 },
      );
    }

    const token = randomUUID();

    const user = await issuePasswordResetToken(
      parsed.data.email,
      token,
    );

    if (!user) {
      return NextResponse.json(
        { message: genericMessage },
        { status: 200 },
      );
    }

    const mailResult = await sendPasswordResetEmail({
      to: user.email,
      name: user.name,
      token,
    });

    return NextResponse.json(
      {
        message: genericMessage,
        resetLink:
          canExposeResetLink() && mailResult.fallback
            ? mailResult.resetUrl
            : undefined,
      },
      { status: 200 },
    );
  } catch (error) {
    console.error(
      "[AUTH] forgot-password exception:",
      error,
    );

    /*
     * Keep public response generic even on internal failure.
     */
    return NextResponse.json(
      { message: genericMessage },
      { status: 200 },
    );
  }
}
