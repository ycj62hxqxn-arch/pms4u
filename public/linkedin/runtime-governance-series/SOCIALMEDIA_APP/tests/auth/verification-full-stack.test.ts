import assert from "node:assert/strict";
import test from "node:test";

import { POST as register } from "../../app/api/auth/register/route";
import { GET as verifyGet, POST as verifyPost } from "../../app/api/auth/verify-email/route";
import { hashVerificationToken, readUsers, type UserRecord } from "../../lib/auth";
import { store } from "../../lib/store";

const INVALID_MESSAGE = "This verification link is invalid, expired, or has already been used. If your account is already verified, you can sign in.";

function makeUser(overrides: Partial<UserRecord> = {}): UserRecord {
  return {
    id: overrides.id ?? "user-1",
    name: overrides.name ?? "Test User",
    email: overrides.email ?? "user@example.com",
    passwordHash: overrides.passwordHash ?? "hash",
    createdAt: overrides.createdAt ?? "2026-09-10T00:00:00.000Z",
    emailVerified: overrides.emailVerified ?? false,
    verificationTokenHash: overrides.verificationTokenHash,
    verificationTokenExpiresAt: overrides.verificationTokenExpiresAt,
    termsAcceptedAt: overrides.termsAcceptedAt ?? "2026-09-10T00:00:00.000Z",
    verificationToken: overrides.verificationToken,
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

test("valid registration returns 201", async () => {
  const originalReadUsers = store.readUsers;
  const originalWriteUsers = store.writeUsers;

  let persisted: UserRecord[] = [];

  store.readUsers = async () => [];
  store.writeUsers = async (users) => {
    persisted = users;
  };

  const request = new Request("http://localhost:3000/api/auth/register", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      name: "Valid Member",
      email: "valid.member@example.com",
      password: "Password123!",
      acceptTerms: true,
    }),
  });

  try {
    const response = await register(request);
    assert.equal(response.status, 201);

    const body = (await response.json()) as { user?: { email?: string } };
    assert.equal(body.user?.email, undefined);
    assert.equal(persisted.length, 1);
    assert.ok(persisted[0].verificationTokenHash);
    assert.ok(persisted[0].verificationTokenExpiresAt);
  } finally {
    store.readUsers = originalReadUsers;
    store.writeUsers = originalWriteUsers;
  }
});

test("duplicate registration returns 409", async () => {
  const originalReadUsers = store.readUsers;
  const originalWriteUsers = store.writeUsers;

  store.readUsers = async () => [
    makeUser({
      email: "dupe@example.com",
      emailVerified: true,
    }),
  ];
  store.writeUsers = async () => {
    throw new Error("must not write on duplicate");
  };

  const request = new Request("http://localhost:3000/api/auth/register", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      name: "Duplicate",
      email: "dupe@example.com",
      password: "Password123!",
      acceptTerms: true,
    }),
  });

  try {
    const response = await register(request);
    assert.equal(response.status, 409);
  } finally {
    store.readUsers = originalReadUsers;
    store.writeUsers = originalWriteUsers;
  }
});

test("invalid registration payload returns 400", async () => {
  const request = new Request("http://localhost:3000/api/auth/register", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ name: "x" }),
  });

  const response = await register(request);
  assert.equal(response.status, 400);
});

test("GET verification link does not mutate verification state", async () => {
  const originalConsume = store.consumeEmailVerificationToken;
  let consumeCalls = 0;

  store.consumeEmailVerificationToken = async () => {
    consumeCalls += 1;
    return null;
  };

  try {
    const request = new Request("http://localhost:3000/api/auth/verify-email?token=get-token");
    const response = await verifyGet(request);

    assert.equal(response.status, 307);
    assert.equal(consumeCalls, 0);
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("valid POST verification returns 200 and success body", async () => {
  const originalConsume = store.consumeEmailVerificationToken;

  store.consumeEmailVerificationToken = async () =>
    makeUser({
      emailVerified: true,
      verificationToken: undefined,
      verificationTokenHash: undefined,
      verificationTokenExpiresAt: undefined,
    });

  const request = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: "raw-token-1" }),
  });

  try {
    const response = await verifyPost(request);
    assert.equal(response.status, 200);

    const body = (await response.json()) as { verified?: boolean; message?: string };
    assert.equal(body.verified, true);
    assert.equal(body.message, "Email verified successfully.");
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("valid POST verification uses token hash and sets session cookie", async () => {
  const originalConsume = store.consumeEmailVerificationToken;

  let receivedHash = "";
  let receivedRawToken = "";

  store.consumeEmailVerificationToken = async (tokenHash, rawToken) => {
    receivedHash = tokenHash;
    receivedRawToken = rawToken;

    return makeUser({
      emailVerified: true,
      verificationToken: undefined,
      verificationTokenHash: undefined,
      verificationTokenExpiresAt: undefined,
    });
  };

  const token = "raw-token-2";
  const request = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token }),
  });

  try {
    const response = await verifyPost(request);
    assert.equal(receivedHash, hashVerificationToken(token));
    assert.equal(receivedRawToken, token);

    const setCookie = response.headers.get("set-cookie") ?? "";
    assert.match(setCookie, /pulsenet_session=/);
    assert.match(setCookie, /HttpOnly/i);
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("second POST with same token is rejected", async () => {
  const originalConsume = store.consumeEmailVerificationToken;

  const consumed = new Set<string>();
  store.consumeEmailVerificationToken = async (tokenHash) => {
    if (consumed.has(tokenHash)) {
      return null;
    }

    consumed.add(tokenHash);
    return makeUser({
      emailVerified: true,
      verificationToken: undefined,
      verificationTokenHash: undefined,
      verificationTokenExpiresAt: undefined,
    });
  };

  const requestA = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: "same-token" }),
  });

  const requestB = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: "same-token" }),
  });

  try {
    const first = await verifyPost(requestA);
    const second = await verifyPost(requestB);

    assert.equal(first.status, 200);
    assert.equal(second.status, 400);

    const body = (await second.json()) as { message?: string };
    assert.equal(body.message, INVALID_MESSAGE);
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("expired token fails safely", async () => {
  const originalConsume = store.consumeEmailVerificationToken;
  store.consumeEmailVerificationToken = async () => null;

  const request = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: "expired-token" }),
  });

  try {
    const response = await verifyPost(request);
    assert.equal(response.status, 400);

    const body = (await response.json()) as { message?: string };
    assert.equal(body.message, INVALID_MESSAGE);
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("random invalid token fails safely", async () => {
  const originalConsume = store.consumeEmailVerificationToken;
  store.consumeEmailVerificationToken = async () => null;

  const request = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: "totally-invalid-token" }),
  });

  try {
    const response = await verifyPost(request);
    assert.equal(response.status, 400);

    const body = (await response.json()) as { message?: string };
    assert.equal(body.message, INVALID_MESSAGE);
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("scanner GET prefetch before POST does not consume token", async () => {
  const originalConsume = store.consumeEmailVerificationToken;

  let consumeCalls = 0;
  store.consumeEmailVerificationToken = async () => {
    consumeCalls += 1;
    return makeUser({
      emailVerified: true,
      verificationToken: undefined,
      verificationTokenHash: undefined,
      verificationTokenExpiresAt: undefined,
    });
  };

  const getRequest = new Request("http://localhost:3000/api/auth/verify-email?token=prefetch-token");
  const postRequest = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: "prefetch-token" }),
  });

  try {
    const getResponse = await verifyGet(getRequest);
    const postResponse = await verifyPost(postRequest);

    assert.equal(getResponse.status, 307);
    assert.equal(postResponse.status, 200);
    assert.equal(consumeCalls, 1);
  } finally {
    store.consumeEmailVerificationToken = originalConsume;
  }
});

test("database error does not masquerade as empty users array", async () => {
  const originalReadUsers = store.readUsers;
  store.readUsers = async () => {
    throw new Error("database unavailable");
  };

  try {
    await assert.rejects(() => readUsers(), /database unavailable/);
  } finally {
    store.readUsers = originalReadUsers;
  }
});
