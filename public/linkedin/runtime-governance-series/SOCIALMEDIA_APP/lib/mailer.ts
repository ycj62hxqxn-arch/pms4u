type VerificationPayload = {
  to: string;
  name: string;
  token: string;
};

function getAppUrl() {
  const fromEnv = process.env.NEXT_PUBLIC_APP_URL;
  if (fromEnv) return fromEnv.replace(/\/$/, "");
  if (process.env.VERCEL_URL) return `https://${process.env.VERCEL_URL}`;
  return "http://localhost:3000";
}

function extractEmailDomain(value: string | undefined) {
  if (!value) return null;

  const angleMatch = value.match(/<([^<>]+)>/);
  const candidate = (angleMatch?.[1] ?? value).trim();
  const at = candidate.lastIndexOf("@");

  if (at === -1 || at === candidate.length - 1) return null;

  return candidate.slice(at + 1).trim().toLowerCase();
}

function extractHostDomain(value: string | undefined) {
  if (!value) return null;

  const host = value.trim().toLowerCase().replace(/\.$/, "");
  const parts = host.split(".").filter(Boolean);

  if (parts.length < 2) return host || null;

  return parts.slice(-2).join(".");
}

function logSmtpRouteDiagnostics(params: {
  smtpHost?: string;
  smtpUser?: string;
  smtpFrom?: string;
}) {
  const smtpHostDomain = extractHostDomain(params.smtpHost);
  const smtpUserDomain = extractEmailDomain(params.smtpUser);
  const fromDomain = extractEmailDomain(params.smtpFrom);

  console.info("[MAIL] SMTP route diagnostics:", {
    smtpHostDomain,
    smtpUserDomain,
    fromDomain,
    fromMatchesUserDomain:
      Boolean(fromDomain) &&
      Boolean(smtpUserDomain) &&
      fromDomain === smtpUserDomain,
  });
}

export async function sendVerificationEmail(payload: VerificationPayload) {
  const verifyUrl = `${getAppUrl()}/verify-email?token=${encodeURIComponent(payload.token)}`;

  // Minimal and reliable default path for serverless: log link if SMTP is not configured.
  const smtpHost = process.env.SMTP_HOST;
  const smtpUser = process.env.SMTP_USER;
  const smtpPass = process.env.SMTP_PASS;
  const smtpFrom = process.env.SMTP_FROM;
  const hasPlaceholderCreds = [smtpUser, smtpPass, smtpFrom]
    .filter(Boolean)
    .some((value) => String(value).includes("replace-with-real"));

  if (!smtpHost || !smtpUser || !smtpPass || !smtpFrom || hasPlaceholderCreds) {
    console.info("[MAIL] SMTP not configured; verification email delivery skipped:", {
      to: payload.to,
    });
    return { delivered: false, fallback: true, verifyUrl };
  }

  const nodemailer = await import("nodemailer");
  const transport = nodemailer.createTransport({
    host: smtpHost,
    port: Number(process.env.SMTP_PORT || 587),
    secure: String(process.env.SMTP_SECURE || "false") === "true",
    auth: {
      user: smtpUser,
      pass: smtpPass,
    },
  });

  try {
    logSmtpRouteDiagnostics({
      smtpHost,
      smtpUser,
      smtpFrom,
    });

    const info = await transport.sendMail({
      from: smtpFrom,
      to: payload.to,
      subject: "PulseNet: Confirm your email",
      text: `Hi ${payload.name},\n\nPlease confirm your email and activate your member account:\n${verifyUrl}\n\nBy continuing, you agree to the platform regulations accepted during signup.\n\nPulseNet Team`,
      html: `<p>Hi ${payload.name},</p><p>Please confirm your email and activate your member account:</p><p><a href="${verifyUrl}">${verifyUrl}</a></p><p>By continuing, you agree to the platform regulations accepted during signup.</p><p>PulseNet Team</p>`,
    });

    console.info("[MAIL] Verification email accepted by SMTP:", {
      messageId: info.messageId,
      acceptedCount: info.accepted?.length ?? 0,
      rejectedCount: info.rejected?.length ?? 0,
      response: info.response,
    });

    return { delivered: true, fallback: false, verifyUrl };
  } catch (error) {
    console.error("[MAIL] Delivery failed; fallback verification link generated:", {
      to: payload.to,
      message: error instanceof Error ? error.message : String(error),
    });
    return { delivered: false, fallback: true, verifyUrl };
  }
}

type PasswordResetPayload = {
  to: string;
  name: string;
  token: string;
};

export async function sendPasswordResetEmail(
  payload: PasswordResetPayload,
) {
  const resetUrl =
    `${getAppUrl()}/reset-password?token=${encodeURIComponent(payload.token)}`;

  const smtpHost = process.env.SMTP_HOST;
  const smtpUser = process.env.SMTP_USER;
  const smtpPass = process.env.SMTP_PASS;
  const smtpFrom = process.env.SMTP_FROM;

  const hasPlaceholderCreds = [smtpUser, smtpPass, smtpFrom]
    .filter(Boolean)
    .some((value) =>
      String(value).includes("replace-with-real"),
    );

  if (
    !smtpHost ||
    !smtpUser ||
    !smtpPass ||
    !smtpFrom ||
    hasPlaceholderCreds
  ) {
    console.info(
      "[MAIL] SMTP not configured; password reset delivery skipped:",
      { to: payload.to },
    );

    return {
      delivered: false,
      fallback: true,
      resetUrl,
    };
  }

  const nodemailer = await import("nodemailer");

  const transport = nodemailer.createTransport({
    host: smtpHost,
    port: Number(process.env.SMTP_PORT || 587),
    secure:
      String(process.env.SMTP_SECURE || "false") === "true",
    auth: {
      user: smtpUser,
      pass: smtpPass,
    },
  });

  try {
    logSmtpRouteDiagnostics({
      smtpHost,
      smtpUser,
      smtpFrom,
    });

    const info = await transport.sendMail({
      from: smtpFrom,
      to: payload.to,
      subject: "PulseNet: Reset your password",
      text:
        `Hi ${payload.name},\n\n` +
        `A password reset was requested for your PulseNet account.\n\n` +
        `Reset your password here:\n${resetUrl}\n\n` +
        `This link expires shortly and can only be used once.\n\n` +
        `If you did not request this, you can ignore this email.\n\n` +
        `PulseNet Team`,
      html:
        `<p>Hi ${payload.name},</p>` +
        `<p>A password reset was requested for your PulseNet account.</p>` +
        `<p><a href="${resetUrl}">Reset your password</a></p>` +
        `<p>This link expires shortly and can only be used once.</p>` +
        `<p>If you did not request this, you can ignore this email.</p>` +
        `<p>PulseNet Team</p>`,
    });

    console.info(
      "[MAIL] Password reset email accepted by SMTP:",
      {
        messageId: info.messageId,
        acceptedCount: info.accepted?.length ?? 0,
        rejectedCount: info.rejected?.length ?? 0,
        response: info.response,
      },
    );

    return {
      delivered: true,
      fallback: false,
      resetUrl,
    };
  } catch (error) {
    console.error(
      "[MAIL] Password reset delivery failed:",
      {
        to: payload.to,
        message:
          error instanceof Error
            ? error.message
            : String(error),
      },
    );

    return {
      delivered: false,
      fallback: true,
      resetUrl,
    };
  }
}
