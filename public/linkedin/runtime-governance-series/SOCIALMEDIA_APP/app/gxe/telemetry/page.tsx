"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

type TelemetryEvent = {
  eventId: string;
  eventType: string;
  occurredAt: string;
  decision?: string;
  status?: string;
  riskScore?: number;
  source: string;
};

type ResponseData = {
  summary: {
    totalEvents: number;
    averageRiskScore: number | null;
    byDecision: Record<string, number>;
  };
  events: TelemetryEvent[];
};

export default function TelemetryPage() {
  const [data, setData] = useState<ResponseData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;

    const load = async () => {
      try {
        const response = await fetch("/api/gxe/telemetry?limit=100", {
          cache: "no-store",
        });

        const contentType = response.headers.get("content-type") ?? "";
        const rawBody = await response.text();

        if (!response.ok) {
          throw new Error(
            `Telemetry API failed (${response.status}): ${rawBody.slice(0, 500)}`,
          );
        }

        if (!contentType.includes("application/json")) {
          throw new Error(
            `Telemetry API returned ${
              contentType || "unknown content type"
            } instead of JSON`,
          );
        }

        const result = JSON.parse(rawBody) as ResponseData;

        if (active) {
          setData(result);
          setError(null);
        }
      } catch (cause) {
        if (active) {
          const message =
            cause instanceof Error
              ? cause.message
              : "Telemetry could not be loaded.";

          setError(message);
          console.error("Telemetry load failed:", cause);
        }
      }
    };

    void load();

    const timer = window.setInterval(() => {
      void load();
    }, 3000);

    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const decisionCount = data
    ? Object.values(data.summary.byDecision).reduce(
        (total, count) => total + count,
        0,
      )
    : 0;

  return (
    <main className="min-h-screen bg-zinc-950 px-5 py-10 text-zinc-100">
      <div className="mx-auto max-w-6xl space-y-8">
        <header>
          <p className="text-sm font-semibold uppercase tracking-[0.24em] text-cyan-400">
            GXE Phase 5
          </p>

          <div className="mt-2 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h1 className="text-3xl font-semibold">Event Telemetry</h1>

              <p className="mt-2 text-sm text-zinc-400">
                Live constitutional, policy, risk and execution activity.
              </p>
            </div>

            <nav className="flex gap-3 text-sm">
              <Link
                href="/gxe/observatory"
                className="rounded-lg border border-zinc-700 px-3 py-2"
              >
                Observatory
              </Link>

              <Link
                href="/gxe/runtime"
                className="rounded-lg border border-zinc-700 px-3 py-2"
              >
                Runtime
              </Link>
            </nav>
          </div>
        </header>

        {error ? (
          <section className="rounded-2xl border border-red-900 bg-red-950/40 p-5">
            <p className="font-medium text-red-300">
              Telemetry is unavailable
            </p>

            <p className="mt-2 break-words text-sm text-red-400">
              {error}
            </p>
          </section>
        ) : null}

        <section className="grid gap-4 sm:grid-cols-3">
          {[
            ["Events", data?.summary.totalEvents ?? 0],
            ["Average risk", data?.summary.averageRiskScore ?? "—"],
            ["Decisions", decisionCount],
          ].map(([label, value]) => (
            <article
              key={String(label)}
              className="rounded-2xl border border-zinc-800 bg-zinc-900 p-5"
            >
              <p className="text-xs uppercase tracking-wider text-zinc-500">
                {label}
              </p>

              <p className="mt-3 text-3xl font-semibold">{value}</p>
            </article>
          ))}
        </section>

        <section className="rounded-2xl border border-zinc-800 bg-zinc-900 p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-medium">Live event stream</h2>

              <p className="mt-1 text-xs text-zinc-500">
                Refreshes every three seconds
              </p>
            </div>

            <span className="rounded-full border border-emerald-800 px-3 py-1 text-xs text-emerald-300">
              LIVE
            </span>
          </div>

          <div className="mt-5 overflow-x-auto">
            {!data || data.events.length === 0 ? (
              <p className="py-12 text-center text-sm text-zinc-500">
                No telemetry events recorded yet.
              </p>
            ) : (
              <table className="w-full min-w-[700px] text-left text-sm">
                <thead className="text-xs uppercase text-zinc-500">
                  <tr>
                    <th className="pb-3">Time</th>
                    <th className="pb-3">Type</th>
                    <th className="pb-3">Decision</th>
                    <th className="pb-3">Status</th>
                    <th className="pb-3">Risk</th>
                    <th className="pb-3">Source</th>
                  </tr>
                </thead>

                <tbody className="divide-y divide-zinc-800">
                  {data.events.map((event) => (
                    <tr key={event.eventId}>
                      <td className="py-3 text-zinc-400">
                        {new Date(event.occurredAt).toLocaleTimeString()}
                      </td>

                      <td className="py-3">{event.eventType}</td>

                      <td className="py-3">
                        {event.decision ?? "—"}
                      </td>

                      <td className="py-3">{event.status ?? "—"}</td>

                      <td className="py-3">
                        {event.riskScore ?? "—"}
                      </td>

                      <td className="py-3 text-zinc-400">
                        {event.source}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>
      </div>
    </main>
  );
}