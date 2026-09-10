import { NextResponse } from "next/server";
import { z } from "zod";
import { consumeEmailVerificationToken, createSessionToken, getSessionCookieName } from "@/lib/auth";

const invalidMessage = "This verification link is invalid, expired, or has already been used. If your account is already verified, you can sign in.";
const verifyBodySchema = z.object({
  token: z.string().trim().min(1).max(512),
});

export async function GET(request: Request) {
  const url = new URL(request.url);
  const token = url.searchParams.get("token")?.trim();

  const verifyUrl = new URL("/verify-email", url.origin);

  if (token) {
    verifyUrl.searchParams.set("token", token);
  }

  return NextResponse.redirect(verifyUrl);
}

export async function POST(request: Request) {
  const body = await request.json().catch(() => null);
  const parsed = verifyBodySchema.safeParse(body);

  if (!parsed.success) {
    return NextResponse.json({ message: invalidMessage }, { status: 400 });
  }

  const user = await consumeEmailVerificationToken(parsed.data.token);

  if (!user) {
    return NextResponse.json({ message: invalidMessage }, { status: 400 });
  }

  const sessionToken = await createSessionToken(user);
  const response = NextResponse.json({
    verified: true,
    message: "Email verified successfully.",
  });
  response.cookies.set(getSessionCookieName(), sessionToken, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });

  return response;
}
