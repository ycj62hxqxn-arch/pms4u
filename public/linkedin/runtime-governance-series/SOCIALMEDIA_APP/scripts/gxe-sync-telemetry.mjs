const response = await fetch("http://localhost:3000/api/gxe/telemetry/bridge/sync", { method: "POST" });
const body = await response.json();
if (!response.ok) { console.error(body); process.exit(1); }
console.log(JSON.stringify(body, null, 2));
