import { store } from "./store";
import bcrypt from "bcryptjs";
import { SignJWT, jwtVerify } from "jose";
import { createHash } from "node:crypto";
export async function rotateEmailVerificationToken(
  email: string,
  rawToken: string,
): Promise<UserRecord | null> {
  const tokenHash = hashVerificationToken(rawToken);
  const expiresAt = getVerificationTokenExpiryDate();

  return store.rotateEmailVerificationToken(
    email,
    tokenHash,
    expiresAt,
  );
}

export async function beginEmailVerificationTokenRotation(
  email: string,
  rawToken: string,
): Promise<{
  user: UserRecord;
  previousTokenHash?: string;
  previousTokenExpiresAt?: string;
} | null> {
  const tokenHash = hashVerificationToken(rawToken);
  const expiresAt = getVerificationTokenExpiryDate();

  return store.rotateEmailVerificationTokenWithPrevious(
    email,
    tokenHash,
    expiresAt,
  );
}

export async function rollbackEmailVerificationTokenRotation(
  email: string,
  candidateRawToken: string,
  previousTokenHash?: string,
  previousTokenExpiresAt?: string,
): Promise<boolean> {
  return store.restoreEmailVerificationTokenIfCurrent(
    email,
    hashVerificationToken(candidateRawToken),
    previousTokenHash,
    previousTokenExpiresAt,
  );
}

export type UserRecord = {
  id: string;
  name: string;
  email: string;
  passwordHash: string;
  createdAt: string;
  emailVerified?: boolean;
  verificationToken?: string;
  verificationTokenHash?: string;
  verificationTokenExpiresAt?: string;
  passwordResetTokenHash?: string;
  passwordResetTokenExpiresAt?: string;
  termsAcceptedAt?: string;
  bio?: string;
  location?: string;
  role?: string;
  pmsMemberId?: string;
  pmsWorkspace?: string;
  connectedTo?: string[];
  avatar?: string;
  website?: string;
  followers?: string[];
  following?: string[];
};

type PublicUser = Pick<
  UserRecord,
  "id" | "name" | "createdAt" | "bio" | "location" | "avatar" | "website" | "followers" | "following"
>;

const SESSION_COOKIE = "pulsenet_session";
const DEFAULT_VERIFICATION_TOKEN_TTL_MS = 1000 * 60 * 60 * 24;
const DEFAULT_PASSWORD_RESET_TOKEN_TTL_MS = 1000 * 60 * 30;


function getErrorCode(error: unknown): unknown {
  if (
    typeof error === "object" &&
    error !== null &&
    "code" in error
  ) {
    return (error as { code?: unknown }).code;
  }

  return undefined;
}

function getJwtSecret(): Uint8Array {
  const secret = process.env.NEXTAUTH_SECRET || process.env.JWT_SECRET;

  if (!secret) {
    if (process.env.NODE_ENV === "production") {
      throw new Error("JWT secret is not configured.");
    }

    return new TextEncoder().encode("pulsenet-dev-secret-change-in-prod");
  }

  return new TextEncoder().encode(secret);
}

export async function readUsers(): Promise<UserRecord[]> {
  try {
    return await store.readUsers();
  } catch (error) {
    console.error("[AUTH] readUsers failed:", {
      message: error instanceof Error ? error.message : String(error),
      code: getErrorCode(error),
    });
    throw error;
  }
}

export async function writeUsers(users: UserRecord[]) {
  try {
    await store.writeUsers(users);
  } catch (error) {
    console.error("[AUTH] writeUsers failed:", {
      message: error instanceof Error ? error.message : String(error),
      stack: error instanceof Error ? error.stack : undefined,
      code: getErrorCode(error),
    });
    throw error;
  }
}

export function toPublicUser(user: UserRecord): PublicUser {
  return {
    id: user.id,
    name: user.name,
    createdAt: user.createdAt,
    bio: user.bio,
    location: user.location,
    avatar: user.avatar,
    website: user.website,
    followers: user.followers,
    following: user.following,
  };
}

export async function hashPassword(password: string) {
  return bcrypt.hash(password, 10);
}

export async function verifyPassword(password: string, passwordHash: string) {
  return bcrypt.compare(password, passwordHash);
}

export async function createSessionToken(user: UserRecord) {
  return new SignJWT({ sub: user.id, email: user.email, name: user.name })
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime("7d")
    .sign(getJwtSecret());
}

export async function verifySessionToken(token: string) {
  const { payload } = await jwtVerify(token, getJwtSecret());
  return {
    userId: String(payload.sub ?? ""),
    email: String(payload.email ?? ""),
    name: String(payload.name ?? ""),
  };
}

export function getSessionCookieName() {
  return SESSION_COOKIE;
}

export function hashVerificationToken(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}

export function getVerificationTokenExpiryDate(now = new Date()): Date {
  const ttlFromEnv = Number(process.env.EMAIL_VERIFICATION_TOKEN_TTL_MS ?? DEFAULT_VERIFICATION_TOKEN_TTL_MS);
  const ttlMs = Number.isFinite(ttlFromEnv) && ttlFromEnv > 0
    ? ttlFromEnv
    : DEFAULT_VERIFICATION_TOKEN_TTL_MS;

  return new Date(now.getTime() + ttlMs);
}

export async function consumeEmailVerificationToken(token: string): Promise<UserRecord | null> {
  const tokenHash = hashVerificationToken(token);
  return store.consumeEmailVerificationToken(tokenHash, token, new Date());
}

export function hashPasswordResetToken(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}

export function getPasswordResetTokenExpiryDate(now = new Date()): Date {
  const ttlFromEnv = Number(
    process.env.PASSWORD_RESET_TOKEN_TTL_MS ??
      DEFAULT_PASSWORD_RESET_TOKEN_TTL_MS,
  );

  const ttlMs =
    Number.isFinite(ttlFromEnv) && ttlFromEnv > 0
      ? ttlFromEnv
      : DEFAULT_PASSWORD_RESET_TOKEN_TTL_MS;

  return new Date(now.getTime() + ttlMs);
}

export async function issuePasswordResetToken(
  email: string,
  rawToken: string,
): Promise<UserRecord | null> {
  const tokenHash = hashPasswordResetToken(rawToken);
  const expiresAt = getPasswordResetTokenExpiryDate();

  return store.issuePasswordResetToken(email, tokenHash, expiresAt);
}

export async function consumePasswordResetToken(
  rawToken: string,
  newPassword: string,
): Promise<UserRecord | null> {
  const tokenHash = hashPasswordResetToken(rawToken);
  const passwordHash = await hashPassword(newPassword);

  return store.consumePasswordResetToken(
    tokenHash,
    passwordHash,
    new Date(),
  );
}
