import assert from "node:assert/strict";
import test from "node:test";

import {
  validateEvaluationRequest,
} from "../../lib/ckernel/validation";

const validProof = {
  keyId: "pulsenet-service-1",
  requestId: "request-1",
  nonce: "nonce-1",
  issuedAt: "2026-09-11T00:35:12Z",
  expiresAt: "2026-09-11T00:37:12Z",
  signature: "ab".repeat(64),
};

test(
  "valid signed constitutional request is admitted",
  () => {
    const result =
      validateEvaluationRequest({
        intent: "publish governed contribution",
        authority: {
          actor: "operator-1",
          roles: ["member"],
        },
        authorityProof: validProof,
        context: {
          risk: "low",
        },
        evidence: [],
      });

    assert.equal(result.valid, true);

    if (result.valid) {
      assert.equal(
        result.value.intent,
        "publish governed contribution",
      );

      assert.equal(
        result.value.authorityProof.keyId,
        "pulsenet-service-1",
      );
    }
  },
);

test(
  "missing authority proof is rejected",
  () => {
    const result =
      validateEvaluationRequest({
        intent: "publish contribution",
        authority: {
          actor: "operator-1",
          roles: ["member"],
        },
      });

    assert.equal(result.valid, false);

    if (!result.valid) {
      assert.equal(
        result.error,
        "authorityProof is required.",
      );
    }
  },
);

test(
  "missing intent is rejected",
  () => {
    const result =
      validateEvaluationRequest({
        authority: {
          actor: "operator-1",
          roles: ["member"],
        },
        authorityProof: validProof,
      });

    assert.equal(result.valid, false);
  },
);

test(
  "missing authority actor is rejected",
  () => {
    const result =
      validateEvaluationRequest({
        intent: "publish contribution",
        authority: {
          actor: "",
          roles: ["member"],
        },
        authorityProof: validProof,
      });

    assert.equal(result.valid, false);
  },
);

test(
  "authority roles must be strings",
  () => {
    const result =
      validateEvaluationRequest({
        intent: "publish contribution",
        authority: {
          actor: "operator-1",
          roles: [123],
        },
        authorityProof: validProof,
      });

    assert.equal(result.valid, false);
  },
);

test(
  "invalid Ed25519 signature shape is rejected",
  () => {
    const result =
      validateEvaluationRequest({
        intent: "publish contribution",
        authority: {
          actor: "operator-1",
          roles: ["member"],
        },
        authorityProof: {
          ...validProof,
          signature: "not-a-signature",
        },
      });

    assert.equal(result.valid, false);
  },
);

test(
  "signed fields are not normalized by validation",
  () => {
    const result =
      validateEvaluationRequest({
        intent: " publish contribution ",
        authority: {
          actor: " operator-1 ",
          roles: ["member"],
        },
        authorityProof: validProof,
      });

    assert.equal(result.valid, true);

    if (result.valid) {
      assert.equal(
        result.value.intent,
        " publish contribution ",
      );

      assert.equal(
        result.value.authority.actor,
        " operator-1 ",
      );
    }
  },
);
