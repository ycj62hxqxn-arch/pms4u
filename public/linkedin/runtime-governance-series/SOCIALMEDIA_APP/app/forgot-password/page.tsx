"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function onSubmit(
    e: FormEvent<HTMLFormElement>,
  ) {
    e.preventDefault();

    if (loading) return;

    setLoading(true);
    setMessage("");
    setError("");

    try {
      const res = await fetch(
        "/api/auth/forgot-password",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ email }),
        },
      );

      const data = (await res.json().catch(() => ({}))) as {
        message?: string;
      };

      if (!res.ok) {
        setError(
          data.message ?? "Request failed.",
        );
        return;
      }

      setMessage(
        data.message ??
          "If an eligible account exists, recovery instructions have been sent.",
      );
    } catch {
      setError(
        "Unable to submit the request.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#0f0f11] px-4">
      <Link
        href="/"
        className="mb-8 text-2xl font-bold tracking-tight"
      >
        Pulse
        <span className="text-violet-400">
          Net
        </span>
      </Link>

      <div className="w-full max-w-sm">
        <h1 className="text-2xl font-bold text-white">
          Reset your password
        </h1>

        <p className="mt-1 text-sm text-zinc-400">
          Enter your email address and we will send
          recovery instructions if the account is eligible.
        </p>

        <form
          onSubmit={onSubmit}
          className="mt-8 space-y-4"
        >
          <div>
            <label className="mb-1.5 block text-xs font-medium text-zinc-400">
              Email
            </label>

            <input
              type="email"
              required
              value={email}
              onChange={(e) =>
                setEmail(e.target.value)
              }
              placeholder="you@example.com"
              className="w-full rounded-xl border border-white/[0.1] bg-[#16161a] px-4 py-3 text-sm text-white placeholder:text-zinc-600 outline-none transition focus:border-violet-500 focus:ring-1 focus:ring-violet-500/40"
            />
          </div>

          {message && (
            <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-300">
              {message}
            </p>
          )}

          {error && (
            <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-xl bg-violet-600 px-4 py-3 text-sm font-semibold text-white transition-colors hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading
              ? "Sending…"
              : "Send recovery instructions"}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-zinc-500">
          <Link
            href="/login"
            className="font-semibold text-violet-400 hover:text-violet-300"
          >
            Back to sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
