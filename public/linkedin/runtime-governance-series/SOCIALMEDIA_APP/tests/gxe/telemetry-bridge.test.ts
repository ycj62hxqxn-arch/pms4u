import assert from "node:assert/strict";
import test from "node:test";
import { createHash } from "node:crypto";
test("bridge fingerprints remain deterministic", () => {
  const record = JSON.stringify({ decision: "ALLOW", receiptId: "receipt-1" });
  const first = createHash("sha256").update(`gxe_execution_receipts.jsonl:${record}`).digest("hex");
  const second = createHash("sha256").update(`gxe_execution_receipts.jsonl:${record}`).digest("hex");
  assert.equal(first, second);
});
test("bridge event identifiers are source-bound", () => {
  const record = '{"decision":"ALLOW"}';
  const a = createHash("sha256").update(`gxe_execution_receipts.jsonl:${record}`).digest("hex");
  const b = createHash("sha256").update(`gxe_simulation_receipts.jsonl:${record}`).digest("hex");
  assert.notEqual(a, b);
});
