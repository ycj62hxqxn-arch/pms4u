import assert from "node:assert/strict";
import test from "node:test";
import { createDelegation, createOverride } from "../../lib/gxe/governance";

test("self delegation is rejected", async () => {
  await assert.rejects(() => createDelegation({
    delegatorId: "actor-1",
    delegateId: "actor-1",
    scopes: ["execute:PAYMENT"],
    validFrom: "2026-01-01T00:00:00.000Z",
    validUntil: "2099-01-01T00:00:00.000Z",
    nonTransferable: true,
  }), /self-delegation/i);
});

test("override requires evidence", async () => {
  await assert.rejects(() => createOverride({
    executionRequestId: "req-1",
    policyId: "policy-1",
    requestedBy: "actor-1",
    approvedBy: ["actor-2"],
    justification: "Emergency action",
    evidenceRefs: [],
    expiresAt: "2099-01-01T00:00:00.000Z",
  }), /evidence/i);
});
