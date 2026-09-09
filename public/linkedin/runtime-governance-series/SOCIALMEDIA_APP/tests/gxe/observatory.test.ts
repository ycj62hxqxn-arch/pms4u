import assert from "node:assert/strict";
import test from "node:test";

import { summarizeGxeRecords } from "../../lib/gxe/observatory";

test("observatory summarizes decisions, status and risk", () => {
  const summary = summarizeGxeRecords([
    {
      decision: { decision: "GO" },
      result: { status: "EXECUTED" },
      risk: { score: 20, band: "LOW" },
      createdAt: "2026-07-27T20:00:00.000Z",
    },
    {
      decision: "STOP",
      status: "DENIED",
      riskScore: 80,
      riskBand: "CRITICAL",
      createdAt: "2026-07-27T21:00:00.000Z",
    },
  ]);

  assert.equal(summary.totalRecords, 2);
  assert.equal(summary.decisions.GO, 1);
  assert.equal(summary.decisions.STOP, 1);
  assert.equal(summary.statuses.EXECUTED, 1);
  assert.equal(summary.statuses.DENIED, 1);
  assert.equal(summary.riskBands.LOW, 1);
  assert.equal(summary.riskBands.CRITICAL, 1);
  assert.equal(summary.averageRiskScore, 50);
  assert.equal(summary.latestActivityAt, "2026-07-27T21:00:00.000Z");
});

test("observatory handles an empty record set", () => {
  const summary = summarizeGxeRecords([]);

  assert.equal(summary.totalRecords, 0);
  assert.equal(summary.averageRiskScore, null);
  assert.equal(summary.latestActivityAt, null);
  assert.deepEqual(summary.decisions, {});
});
