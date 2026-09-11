import assert from "node:assert/strict";
import test from "node:test";

import { POST as resendVerification } from "../../app/api/auth/resend-verification/route";
import { store } from "../../lib/store";
import type { UserRecord } from "../../lib/auth";

const GENERIC_MESSAGE =
  "If an eligible account exists, a verification email has been sent.";

function makeUser(overrides: Partial<UserRecord> = {}): UserRecord {
  return {
    id: overrides.id ?? "user-1",
    name: overrides.name ?? "Test User",
    email: overrides.email ?? "user@example.com",
    passwordHash: overrides.passwordHash ?? "hash",
    createdAt: overrides.createdAt ?? "2026-09-10T00:00:00.000Z",
    emailVerified: overrides.emailVerified ?? false,
    verificationToken: overrides.verificationToken,
    verificationTokenHash: overrides.verificationTokenHash,
    verificationTokenExpiresAt: overrides.verificationTokenExpiresAt,
    termsAcceptedAt:
      overrides.termsAcceptedAt ?? "2026-09-10T00:00:00.000Z",
    bio: overrides.bio,
    location: overrides.location,
    role: overrides.role,
    pmsMemberId: overrides.pmsMemberId,
    pmsWorkspace: overrides.pmsWorkspace,
    connectedTo: overrides.connectedTo ?? [],
    avatar: overrides.avatar,
    website: overrides.website,
    followers: overrides.followers ?? [],
    following: overrides.following ?? [],
  };
}

test("resend rejects invalid email payload", async () => {
  const request = new Request(
    "http://localhost:3000/api/auth/resend-verification",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "not-an-email" }),
    },
  );

  const response = await resendVerification(request);

  assert.equal(response.status, 400);

  const body = (await response.json()) as { message?: string };
  assert.equal(body.message, "Invalid email provided.");
});

test("resend returns generic response when no eligible user exists", async () => {
  const originalRotate = store.rotateEmailVerificationToken;

  store.rotateEmailVerificationToken = async () => null;

  const request = new Request(
    "http://localhost:3000/api/auth/resend-verification",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "missing@example.com" }),
    },
  );

  try {
    const response = await resendVerification(request);

    assert.equal(response.status, 200);

    const body = (await response.json()) as {
      message?: string;
      verificationLink?: string;
    };

    assert.equal(body.message, GENERIC_MESSAGE);
    assert.equal(body.verificationLink, undefined);
  } finally {
    store.rotateEmailVerificationToken = originalRotate;
  }
});

test("resend rotates verification token for eligible user", async () => {
  const originalRotate = store.rotateEmailVerificationToken;

  let receivedEmail = "";
  let receivedHash = "";
  let receivedExpiry: Date | undefined;

  store.rotateEmailVerificationToken = async (
    email,
    tokenHash,
    expiresAt,
  ) => {
    receivedEmail = email;
    receivedHash = tokenHash;
    receivedExpiry = expiresAt;

    return makeUser({
      email,
      emailVerified: false,
      verificationToken: undefined,
      verificationTokenHash: tokenHash,
      verificationTokenExpiresAt: expiresAt.toISOString(),
    });
  };

  const request = new Request(
    "http://localhost:3000/api/auth/resend-verification",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "USER@EXAMPLE.COM" }),
    },
  );

  try {
    const response = await resendVerification(request);

    assert.equal(response.status, 200);
    assert.equal(receivedEmail, "user@example.com");
    assert.match(receivedHash, /^[a-f0-9]{64}$/);
    assert.ok(receivedExpiry instanceof Date);
    assert.ok(receivedExpiry.getTime() > Date.now());

    const body = (await response.json()) as { message?: string };
    assert.equal(body.message, GENERIC_MESSAGE);
  } finally {
    store.rotateEmailVerificationToken = originalRotate;
  }
});

test("resend does not expose verification link in production", async () => {
  const originalRotate = store.rotateEmailVerificationToken;
  const originalNodeEnv = process.env.NODE_ENV;

  store.rotateEmailVerificationToken = async (
    email,
    tokenHash,
    expiresAt,
  ) =>
    makeUser({
      email,
      emailVerified: false,
      verificationTokenHash: tokenHash,
      verificationTokenExpiresAt: expiresAt.toISOString(),
    });

  Reflect.set(
    process.env,
    "NODE_ENV",
    "production",
  );

  const request = new Request(
    "http://localhost:3000/api/auth/resend-verification",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "user@example.com" }),
    },
  );

  try {
    const response = await resendVerification(request);

    assert.equal(response.status, 200);

    const body = (await response.json()) as {
      message?: string;
      verificationLink?: string;
    };

    assert.equal(body.message, GENERIC_MESSAGE);
    assert.equal(body.verificationLink, undefined);
  } finally {
    store.rotateEmailVerificationToken = originalRotate;

    if (originalNodeEnv === undefined) {
      Reflect.deleteProperty(
        process.env,
        "NODE_ENV",
      );
    } else {
      Reflect.set(
        process.env,
        "NODE_ENV",
        originalNodeEnv,
      );
    }
  }
});

test("resend fails closed on persistence error", async () => {
  const originalRotate = store.rotateEmailVerificationToken;

  store.rotateEmailVerificationToken = async () => {
    throw new Error("database unavailable");
  };

  const request = new Request(
    "http://localhost:3000/api/auth/resend-verification",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "user@example.com" }),
    },
  );

  try {
    const response = await resendVerification(request);

    assert.equal(response.status, 500);

    const body = (await response.json()) as { message?: string };
    assert.equal(body.message, "Server error.");
  } finally {
    store.rotateEmailVerificationToken = originalRotate;
  }
});
