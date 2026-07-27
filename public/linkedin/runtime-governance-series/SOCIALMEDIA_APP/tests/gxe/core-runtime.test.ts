import assert from "node:assert/strict";
import test from "node:test";
import { canonicalize, evaluateCorePolicy, sha256 } from "../../lib/gxe";

test("canonical hashing is stable", () => {
  assert.equal(sha256({ b: 2, a: 1 }), sha256({ a: 1, b: 2 }));
  assert.equal(canonicalize({ b: 2, a: 1 }), '{"a":1,"b":2}');
});

test("simulation is admissible", () => {
  const outcome = evaluateCorePolicy({ requestId: "r1", mode: "SIMULATION", action: { type: "PAYMENT", target: "invoice" }, context: { actorId: "actor", actorRoles: ["operator"], authorityScopes: [], environment: "test" }, requestedAt: "2026-01-01T00:00:00.000Z" });
  assert.equal(outcome.decision, "GO");
});

test("production payment stops without scope", () => {
  const outcome = evaluateCorePolicy({ requestId: "r2", mode: "PRODUCTION", action: { type: "PAYMENT", target: "invoice" }, context: { actorId: "actor", actorRoles: ["operator"], authorityScopes: [], environment: "production", constitutionalReceiptId: "c1", kgeTraceId: "t1" }, requestedAt: "2026-01-01T00:00:00.000Z" });
  assert.equal(outcome.decision, "STOP");
});
