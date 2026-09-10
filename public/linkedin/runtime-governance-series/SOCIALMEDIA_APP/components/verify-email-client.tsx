"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

const INVALID_MESSAGE = "This verification link is invalid, expired, or has already been used. If your account is already verified, you can sign in.";

type VerifyEmailClientProps = {
  token: string;
};

export default function VerifyEmailClient({ token }: VerifyEmailClientProps) {
  const router = useRouter();
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState(token ? "" : INVALID_MESSAGE);

  async function onVerify() {
    if (!token || loading) {
      return;
    }

    setLoading(true);
    setMessage("");

    try {
      const response = await fetch("/api/auth/verify-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      });

      const data = (await response.json().catch(() => ({}))) as { message?: string; verified?: boolean };

      if (!response.ok) {
        setLoading(false);
        setMessage(data.message ?? INVALID_MESSAGE);
        return;
      }

      if (data.verified) {
        router.replace("/feed?verified=1");
        return;
      }

      setLoading(false);
      setMessage(data.message ?? INVALID_MESSAGE);
    } catch {
      setLoading(false);
      setMessage("Verification failed. Please try again.");
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#0f0f11] px-4">
      <Link href="/" className="mb-8 text-2xl font-bold tracking-tight">
        Pulse<span className="text-violet-400">Net</span>
      </Link>

      <div className="w-full max-w-sm">
        <h1 className="text-2xl font-bold text-white">Verify your email</h1>
        <p className="mt-1 text-sm text-zinc-400">Confirm that you want to activate your PulseNet account.</p>

        {message && (
          <p className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
            {message}
          </p>
        )}

        <button
          type="button"
          onClick={onVerify}
          disabled={!token || loading}
          className="mt-8 w-full rounded-xl bg-violet-600 px-4 py-3 text-sm font-semibold text-white transition-colors hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? "Verifying…" : "Verify email"}
        </button>

        <p className="mt-6 text-center text-sm text-zinc-500">
          Already verified?{" "}
          <Link href="/login" className="font-semibold text-violet-400 transition-colors hover:text-violet-300">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
