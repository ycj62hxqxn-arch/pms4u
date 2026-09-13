import { randomUUID } from "node:crypto";
import { NextResponse } from "next/server";
import { z } from "zod";
import {
  beginEmailVerificationTokenRotation,
  rollbackEmailVerificationTokenRotation,
} from "@/lib/auth";
import { sendVerificationEmail } from "@/lib/mailer";

const resendSchema = z.object({
  email: z.string().trim().toLowerCase().email(),
});

const genericMessage =
  "If an eligible account exists, a verification email has been sent.";

function canExposeVerificationLink() {
  return process.env.NODE_ENV !== "production";
}

export async function POST(request: Request) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = resendSchema.safeParse(body);

    if (!parsed.success) {
      return NextResponse.json(
        { message: "Invalid email provided." },
        { status: 400 },
      );
    }

    const token = randomUUID();

    const rotation = await beginEmailVerificationTokenRotation(
      parsed.data.email,
      token,
    );

    if (!rotation) {
      return NextResponse.json(
        { message: genericMessage },
        { status: 200 },
      );
    }

    const mailResult = await sendVerificationEmail({
      to: rotation.user.email,
      name: rotation.user.name,
      token,
    });

    if (!mailResult.delivered && process.env.NODE_ENV === "production") {
      const restored = await rollbackEmailVerificationTokenRotation(
        rotation.user.email,
        token,
        rotation.previousTokenHash,
        rotation.previousTokenExpiresAt,
      );

      if (!restored) {
        console.error(
          "[AUTH] Verification token rollback skipped because the candidate token is no longer current.",
          { email: rotation.user.email },
        );
      }
    }

    return NextResponse.json(
      {
        message: genericMessage,
        verificationLink:
          canExposeVerificationLink() && mailResult.fallback
            ? mailResult.verifyUrl
            : undefined,
      },
      { status: 200 },
    );
  } catch (error) {
    console.error("Resend verification exception:", error);

    return NextResponse.json(
      { message: "Server error." },
      { status: 500 },
    );
  }
}
