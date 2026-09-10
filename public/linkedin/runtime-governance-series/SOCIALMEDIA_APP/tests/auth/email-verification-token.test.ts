import assert from "node:assert/strict";
import test from "node:test";

import { getVerificationTokenExpiryDate, hashVerificationToken } from "../../lib/auth";

test("hashVerificationToken generates deterministic sha256 hash", () => {
  const token = "6f638915-4ec8-4171-9b06-6ad0b8600bd2";
  const hash1 = hashVerificationToken(token);
  const hash2 = hashVerificationToken(token);

  assert.equal(hash1, hash2);
  assert.equal(hash1.length, 64);
  assert.notEqual(hash1, token);
});

test("getVerificationTokenExpiryDate uses configured ttl", () => {
  const previous = process.env.EMAIL_VERIFICATION_TOKEN_TTL_MS;
  process.env.EMAIL_VERIFICATION_TOKEN_TTL_MS = "60000";

  const now = new Date("2026-09-10T00:00:00.000Z");
  const expiresAt = getVerificationTokenExpiryDate(now);

  assert.equal(expiresAt.toISOString(), "2026-09-10T00:01:00.000Z");

  if (previous === undefined) {
    delete process.env.EMAIL_VERIFICATION_TOKEN_TTL_MS;
  } else {
    process.env.EMAIL_VERIFICATION_TOKEN_TTL_MS = previous;
  }
});
