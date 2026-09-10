import assert from "node:assert/strict";
import test from "node:test";

import { GET, POST } from "../../app/api/auth/verify-email/route";

const INVALID_MESSAGE = "This verification link is invalid, expired, or has already been used. If your account is already verified, you can sign in.";

test("GET verify-email only redirects to confirmation page", async () => {
  const request = new Request("http://localhost:3000/api/auth/verify-email?token=abc123");
  const response = await GET(request);

  assert.equal(response.status, 307);
  const location = response.headers.get("location");
  assert.equal(location, "http://localhost:3000/verify-email?token=abc123");
});

test("POST verify-email rejects invalid payload", async () => {
  const request = new Request("http://localhost:3000/api/auth/verify-email", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({}),
  });

  const response = await POST(request);
  assert.equal(response.status, 400);

  const body = (await response.json()) as { message?: string };
  assert.equal(body.message, INVALID_MESSAGE);
});
