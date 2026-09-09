
const events = [
  { eventType: "CONSTITUTION_EVALUATED", source: "seed", decision: "ALLOW", status: "DECIDED", payload: { rule: "CSE-RT-001" } },
  { eventType: "RISK_EVALUATED", source: "seed", decision: "ALLOW", status: "ASSESSED", riskScore: 18, payload: { band: "LOW" } },
  { eventType: "RECEIPT_WRITTEN", source: "seed", decision: "ALLOW", status: "EXECUTED", receiptId: "seed-receipt-001", payload: { verified: true } },
];

for (const event of events) {
  const response = await fetch("http://localhost:3000/api/gxe/telemetry", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(event),
  });
  if (!response.ok) throw new Error(`Seed failed: ${response.status}`);
  console.log(await response.json());
}
