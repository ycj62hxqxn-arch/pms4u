import assert from "node:assert/strict";
import test from "node:test";

import {
  evaluatePostConstitutionalBoundary,
} from "../../app/api/posts/route";
import type {
  ConstitutionalEvaluationRequest,
  ConstitutionalReceipt,
} from "../../lib/ckernel/types";

const request: ConstitutionalEvaluationRequest = {
  intent: "publish social contribution",
  authority: {
    actor: "member-1",
    roles: ["member"],
  },
  context: {
    resource: "post",
    operation: "create",
    risk: "low",
  },
  evidence: [],
  authorityProof: {
    keyId: "social-authority",
    requestId: "request-1",
    nonce: "nonce-1",
    issuedAt: "2026-09-11T00:00:00Z",
    expiresAt: "2026-09-11T00:02:00Z",
    signature: "ab".repeat(64),
  },
};

function receipt(
  decision:
    | "ALLOW"
    | "DENY"
    | "REQUIRE_REVIEW",
): ConstitutionalReceipt {
  return {
    receiptId: "receipt-1",
    decision,
    reason: "test",
    constitutionalRules: [],
    intent: request.intent,
    actor: request.authority.actor,
    context: request.context ?? {},
    evidence: request.evidence ?? [],
    timestamp: "2026-09-11T00:00:01Z",
    hash: "cd".repeat(32),
    signature: "ef".repeat(64),
    publicKey: "12".repeat(32),
    runtimeVersion: "test",
  };
}

test(
  "CKERNEL unavailability fails closed with 503",
  async () => {
    const result =
      await evaluatePostConstitutionalBoundary(
        request,
        async () => {
          throw new Error(
            "CKERNEL unavailable",
          );
        },
      );

    assert.equal(result.ok, false);

    if (result.ok) {
      assert.fail(
        "boundary unexpectedly allowed",
      );
    }

    assert.equal(
      result.response.status,
      503,
    );

    const body =
      (await result.response.json()) as {
        message?: string;
      };

    assert.equal(
      body.message,
      "Constitutional runtime unavailable. Post was not created.",
    );
  },
);

test(
  "constitutional denial stops consequence with 403",
  async () => {
    const result =
      await evaluatePostConstitutionalBoundary(
        request,
        async () => receipt("DENY"),
      );

    assert.equal(result.ok, false);

    if (result.ok) {
      assert.fail(
        "boundary unexpectedly allowed",
      );
    }

    assert.equal(
      result.response.status,
      403,
    );
  },
);

test(
  "constitutional review requirement stops consequence with 403",
  async () => {
    const result =
      await evaluatePostConstitutionalBoundary(
        request,
        async () =>
          receipt("REQUIRE_REVIEW"),
      );

    assert.equal(result.ok, false);

    if (result.ok) {
      assert.fail(
        "boundary unexpectedly allowed",
      );
    }

    assert.equal(
      result.response.status,
      403,
    );
  },
);

test(
  "constitutional ALLOW passes receipt across boundary",
  async () => {
    const allowed = receipt("ALLOW");

    const result =
      await evaluatePostConstitutionalBoundary(
        request,
        async () => allowed,
      );

    assert.equal(result.ok, true);

    if (!result.ok) {
      assert.fail(
        "boundary unexpectedly rejected",
      );
    }

    assert.equal(
      result.receipt,
      allowed,
    );
  },
);
