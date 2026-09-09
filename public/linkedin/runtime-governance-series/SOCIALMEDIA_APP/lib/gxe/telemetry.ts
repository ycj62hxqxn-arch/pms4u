
import { randomUUID } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";

export type GxeTelemetryEvent = {
  eventId: string;
  eventType: string;
  occurredAt: string;
  source: string;
  decision?: string;
  status?: string;
  riskScore?: number;
  receiptId?: string;
  payload: Record<string, unknown>;
};

const filePath = () => path.join(process.cwd(), "data", "gxe_telemetry_events.jsonl");

export function createTelemetryEvent(
  input: Omit<GxeTelemetryEvent, "eventId" | "occurredAt"> & {
    eventId?: string;
    occurredAt?: string;
  },
): GxeTelemetryEvent {
  return {
    eventId: input.eventId ?? `gxe_evt_${randomUUID()}`,
    occurredAt: input.occurredAt ?? new Date().toISOString(),
    eventType: input.eventType,
    source: input.source,
    decision: input.decision,
    status: input.status,
    riskScore: input.riskScore,
    receiptId: input.receiptId,
    payload: input.payload ?? {},
  };
}

export async function appendTelemetryEvent(
  input: Omit<GxeTelemetryEvent, "eventId" | "occurredAt"> & {
    eventId?: string;
    occurredAt?: string;
  },
): Promise<GxeTelemetryEvent> {
  const event = createTelemetryEvent(input);
  const target = filePath();
  await fs.mkdir(path.dirname(target), { recursive: true });
  await fs.appendFile(target, `${JSON.stringify(event)}\n`, "utf8");
  return event;
}

export async function readTelemetryEvents(limit = 100): Promise<GxeTelemetryEvent[]> {
  try {
    const content = await fs.readFile(filePath(), "utf8");
    return content
      .split(/\r?\n/)
      .filter(Boolean)
      .flatMap((line) => {
        try { return [JSON.parse(line) as GxeTelemetryEvent]; }
        catch { return []; }
      })
      .sort((a, b) => Date.parse(b.occurredAt) - Date.parse(a.occurredAt))
      .slice(0, Math.min(Math.max(limit, 1), 500));
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
    throw error;
  }
}

export function summarizeTelemetry(events: GxeTelemetryEvent[]) {
  const byType: Record<string, number> = {};
  const byDecision: Record<string, number> = {};
  const scores: number[] = [];

  for (const event of events) {
    byType[event.eventType] = (byType[event.eventType] ?? 0) + 1;
    if (event.decision) byDecision[event.decision] = (byDecision[event.decision] ?? 0) + 1;
    if (typeof event.riskScore === "number") scores.push(event.riskScore);
  }

  return {
    totalEvents: events.length,
    byType,
    byDecision,
    averageRiskScore:
      scores.length ? Number((scores.reduce((a, b) => a + b, 0) / scores.length).toFixed(2)) : null,
    latestEventAt: events[0]?.occurredAt ?? null,
  };
}
