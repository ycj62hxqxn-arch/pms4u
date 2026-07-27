import assert from "node:assert/strict";
import test from "node:test";

import {
  assessRiskFactors,
  calculateRiskScore,
  classifyRisk,
} from "../../lib/gxe/risk";
import type { ExecutionRequest } from "../../lib/gxe";

test("risk score is probability multiplied by impact", () => {
  assert.equal(calculateRiskScore(0.5, 80), 40);
});

test("critical risk begins at seventy", () => {
  assert.equal(classifyRisk(70), "CRITICAL");
});

test("irreversible privileged action produces risk factors", () => {
  const request: ExecutionRequest = {
    requestId: "request-risk-1",
    mode: "SIMULATION",
    action: {
      type: "DELETE_RESOURCE",
      target: "production/customer-records",
      parameters: {
        reversible: false,
        privileged: true,
        personalData: true,
      },
    },
    context: {
      actorId: "actor-1",
      actorRoles: ["operator"],
      authorityScopes: [],
      environment: "production",
    },
    requestedAt: "2026-07-27T00:00:00.000Z",
  };

  const domains = new Set(
    assessRiskFactors(request).map((value) => value.domain),
  );

  assert.equal(domains.has("SECURITY"), true);
  assert.equal(domains.has("OPERATIONAL"), true);
  assert.equal(domains.has("COMPLIANCE"), true);
  assert.equal(domains.has("LEGAL"), true);
});
