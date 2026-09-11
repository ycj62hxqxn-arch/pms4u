import type {
  ConstitutionalAuthorityProof,
  ConstitutionalEvidence,
  UnsignedConstitutionalEvaluationRequest,
} from "./types";

function normalizeCanonicalValue(
  value: unknown,
): unknown {
  if (value === undefined) {
    return undefined;
  }

  if (value === null) {
    return null;
  }

  if (
    typeof value === "string" ||
    typeof value === "number" ||
    typeof value === "boolean"
  ) {
    return value;
  }

  if (Array.isArray(value)) {
    return value.map((item) =>
      normalizeCanonicalValue(item),
    );
  }

  if (typeof value === "object") {
    const record = value as Record<string, unknown>;

    return Object.fromEntries(
      Object.keys(record)
        .sort()
        .flatMap((key) => {
          const normalized =
            normalizeCanonicalValue(record[key]);

          return normalized === undefined
            ? []
            : [[key, normalized]];
        }),
    );
  }

  throw new TypeError(
    `Unsupported canonical value type: ${typeof value}`,
  );
}

export function canonicalizeCKERNEL(
  value: unknown,
): string {
  return JSON.stringify(
    normalizeCanonicalValue(value),
  );
}

function normalizeEvidence(
  evidence:
    | ConstitutionalEvidence[]
    | undefined,
): ConstitutionalEvidence[] {
  return (evidence ?? []).map((item) => ({
    ...(item.id !== undefined
      ? { id: item.id }
      : {}),
    ...(item.digest !== undefined
      ? { digest: item.digest }
      : {}),
    ...(item.type !== undefined
      ? { type: item.type }
      : {}),
  }));
}

export function buildAuthoritySigningPayload(
  request: UnsignedConstitutionalEvaluationRequest,
  proof: Omit<
    ConstitutionalAuthorityProof,
    "signature"
  >,
): Record<string, unknown> {
  return {
    authority: {
      actor: request.authority.actor,
      roles: request.authority.roles,
    },
    context: request.context ?? {},
    evidence: normalizeEvidence(
      request.evidence,
    ),
    expiresAt: proof.expiresAt,
    intent: request.intent,
    issuedAt: proof.issuedAt,
    nonce: proof.nonce,
    requestId: proof.requestId,
  };
}

export function canonicalAuthorityMessage(
  request: UnsignedConstitutionalEvaluationRequest,
  proof: Omit<
    ConstitutionalAuthorityProof,
    "signature"
  >,
): string {
  return canonicalizeCKERNEL(
    buildAuthoritySigningPayload(
      request,
      proof,
    ),
  );
}
