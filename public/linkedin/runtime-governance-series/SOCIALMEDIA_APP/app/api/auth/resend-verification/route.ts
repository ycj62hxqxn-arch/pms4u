import { randomUUID } from "node:crypto";
import { NextResponse } from "next/server";
import { z } from "zod";
import { rotateEmailVerificationToken } from "@/lib/auth";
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

    const user = await rotateEmailVerificationToken(
      parsed.data.email,
      token,
    );

    if (!user) {
      return NextResponse.json(
        { message: genericMessage },
        { status: 200 },
      );
    }

    const mailResult = await sendVerificationEmail({
      to: user.email,
      name: user.name,
      token,
    });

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
