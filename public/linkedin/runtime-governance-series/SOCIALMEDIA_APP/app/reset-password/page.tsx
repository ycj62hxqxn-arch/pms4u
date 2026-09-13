"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

export default function ResetPasswordPage() {
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] =
    useState("");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const params =
      new URLSearchParams(window.location.search);

    setToken(params.get("token")?.trim() ?? "");
  }, []);

  async function onSubmit(
    e: FormEvent<HTMLFormElement>,
  ) {
    e.preventDefault();

    if (loading) return;

    setMessage("");
    setError("");

    if (!token) {
      setError(
        "Password reset link is missing or invalid.",
      );
      return;
    }

    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);

    try {
      const res = await fetch(
        "/api/auth/reset-password",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            token,
            password,
          }),
        },
      );

      const data = (await res.json().catch(() => ({}))) as {
        message?: string;
      };

      if (!res.ok) {
        setError(
          data.message ??
            "Unable to reset password.",
        );
        return;
      }

      setMessage(
        data.message ??
          "Password updated successfully.",
      );

      setPassword("");
      setConfirmPassword("");
    } catch {
      setError(
        "Unable to reset password.",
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
          Choose a new password
        </h1>

        <p className="mt-1 text-sm text-zinc-400">
          Your reset link can only be used once.
        </p>

        <form
          onSubmit={onSubmit}
          className="mt-8 space-y-4"
        >
          <div>
            <label className="mb-1.5 block text-xs font-medium text-zinc-400">
              New password
            </label>

            <input
              type="password"
              minLength={8}
              maxLength={100}
              required
              value={password}
              onChange={(e) =>
                setPassword(e.target.value)
              }
              className="w-full rounded-xl border border-white/[0.1] bg-[#16161a] px-4 py-3 text-sm text-white outline-none transition focus:border-violet-500 focus:ring-1 focus:ring-violet-500/40"
            />
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-zinc-400">
              Confirm password
            </label>

            <input
              type="password"
              minLength={8}
              maxLength={100}
              required
              value={confirmPassword}
              onChange={(e) =>
                setConfirmPassword(e.target.value)
              }
              className="w-full rounded-xl border border-white/[0.1] bg-[#16161a] px-4 py-3 text-sm text-white outline-none transition focus:border-violet-500 focus:ring-1 focus:ring-violet-500/40"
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
              ? "Updating…"
              : "Update password"}
          </button>
        </form>

        {message && (
          <p className="mt-6 text-center text-sm">
            <Link
              href="/login"
              className="font-semibold text-violet-400 hover:text-violet-300"
            >
              Sign in with your new password
            </Link>
          </p>
        )}
      </div>
    </div>
  );
}
