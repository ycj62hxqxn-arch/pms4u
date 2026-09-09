
import assert from "node:assert/strict";
import test from "node:test";
import { createTelemetryEvent, summarizeTelemetry } from "../../lib/gxe/telemetry";

test("creates a telemetry envelope", () => {
  const event = createTelemetryEvent({
    eventId: "evt-1",
    occurredAt: "2026-07-28T12:00:00.000Z",
    eventType: "RISK_EVALUATED",
    source: "test",
    riskScore: 40,
    payload: {},
  });
  assert.equal(event.eventId, "evt-1");
  assert.equal(event.riskScore, 40);
});

test("summarizes telemetry", () => {
  const summary = summarizeTelemetry([
    createTelemetryEvent({
      eventId: "evt-1",
      occurredAt: "2026-07-28T12:00:00.000Z",
      eventType: "EXECUTION_ADMITTED",
      source: "test",
      decision: "ALLOW",
      riskScore: 20,
      payload: {},
    }),
  ]);
  assert.equal(summary.totalEvents, 1);
  assert.equal(summary.byDecision.ALLOW, 1);
  assert.equal(summary.averageRiskScore, 20);
});
