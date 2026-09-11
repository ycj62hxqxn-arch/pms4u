import {
  createPrivateKey,
  randomUUID,
  sign,
} from "node:crypto";

import {
  canonicalAuthorityMessage,
} from "./canonical";

import type {
  ConstitutionalAuthorityProof,
  ConstitutionalEvaluationRequest,
  UnsignedConstitutionalEvaluationRequest,
} from "./types";

const ED25519_PKCS8_SEED_PREFIX = Buffer.from(
  "302e020100300506032b657004220420",
  "hex",
);

const DEFAULT_PROOF_TTL_MS = 2 * 60 * 1000;

function requireEnvironmentValue(
  name: string,
): string {
  const value = process.env[name]?.trim();

  if (!value) {
    throw new Error(
      `${name} is required for constitutional authority signing`,
    );
  }

  return value;
}

function loadAuthorityPrivateKey() {
  const seedHex = requireEnvironmentValue(
    "PMS4U_SOCIAL_AUTHORITY_PRIVATE_KEY_HEX",
  );

  if (!/^[0-9a-fA-F]{64}$/.test(seedHex)) {
    throw new Error(
      "PMS4U_SOCIAL_AUTHORITY_PRIVATE_KEY_HEX must encode a 32-byte Ed25519 seed",
    );
  }

  const seed = Buffer.from(seedHex, "hex");

  return createPrivateKey({
    key: Buffer.concat([
      ED25519_PKCS8_SEED_PREFIX,
      seed,
    ]),
    format: "der",
    type: "pkcs8",
  });
}

export function signConstitutionalRequest(
  request:
    UnsignedConstitutionalEvaluationRequest,
  now = new Date(),
): ConstitutionalEvaluationRequest {
  const keyId = requireEnvironmentValue(
    "PMS4U_SOCIAL_AUTHORITY_KEY_ID",
  );

  const issuedAt = new Date(
    Math.floor(now.getTime() / 1000) * 1000,
  )
    .toISOString()
    .replace(".000Z", "Z");

  const expiresAt = new Date(
    Math.floor(
      (now.getTime() + DEFAULT_PROOF_TTL_MS) / 1000,
    ) * 1000,
  )
    .toISOString()
    .replace(".000Z", "Z");

  const unsignedProof: Omit<
    ConstitutionalAuthorityProof,
    "signature"
  > = {
    keyId,
    requestId: randomUUID(),
    nonce: randomUUID(),
    issuedAt,
    expiresAt,
  };

  const message = canonicalAuthorityMessage(
    request,
    unsignedProof,
  );

  const signature = sign(
    null,
    Buffer.from(message, "utf8"),
    loadAuthorityPrivateKey(),
  ).toString("hex");

  return {
    ...request,
    authorityProof: {
      ...unsignedProof,
      signature,
    },
  };
}
