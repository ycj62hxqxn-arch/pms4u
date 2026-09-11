import type {
  ConstitutionalEvaluationRequest,
  ConstitutionalEvidence,
} from "./types";

export type ValidationResult =
  | {
      valid: true;
      value: ConstitutionalEvaluationRequest;
    }
  | {
      valid: false;
      error: string;
    };

function isNonEmptyString(
  value: unknown,
): value is string {
  return (
    typeof value === "string" &&
    value.trim().length > 0
  );
}

function isEvidence(
  value: unknown,
): value is ConstitutionalEvidence {
  if (
    typeof value !== "object" ||
    value === null ||
    Array.isArray(value)
  ) {
    return false;
  }

  const candidate = value as Record<
    string,
    unknown
  >;

  return (
    (
      candidate.id === undefined ||
      typeof candidate.id === "string"
    ) &&
    (
      candidate.digest === undefined ||
      typeof candidate.digest === "string"
    ) &&
    (
      candidate.type === undefined ||
      typeof candidate.type === "string"
    )
  );
}

export function validateEvaluationRequest(
  value: unknown,
): ValidationResult {
  if (
    typeof value !== "object" ||
    value === null ||
    Array.isArray(value)
  ) {
    return {
      valid: false,
      error: "Request body must be an object.",
    };
  }

  const candidate =
    value as Partial<ConstitutionalEvaluationRequest>;

  if (!isNonEmptyString(candidate.intent)) {
    return {
      valid: false,
      error: "intent is required.",
    };
  }

  if (
    typeof candidate.authority !== "object" ||
    candidate.authority === null ||
    Array.isArray(candidate.authority)
  ) {
    return {
      valid: false,
      error: "authority is required.",
    };
  }

  if (
    !isNonEmptyString(
      candidate.authority.actor,
    )
  ) {
    return {
      valid: false,
      error: "authority.actor is required.",
    };
  }

  if (
    !Array.isArray(
      candidate.authority.roles,
    ) ||
    !candidate.authority.roles.every(
      (role) =>
        typeof role === "string" &&
        role.trim().length > 0,
    )
  ) {
    return {
      valid: false,
      error:
        "authority.roles must be an array of non-empty strings.",
    };
  }

  if (
    typeof candidate.authorityProof !==
      "object" ||
    candidate.authorityProof === null ||
    Array.isArray(
      candidate.authorityProof,
    )
  ) {
    return {
      valid: false,
      error: "authorityProof is required.",
    };
  }

  const proof = candidate.authorityProof;

  if (!isNonEmptyString(proof.keyId)) {
    return {
      valid: false,
      error: "authorityProof.keyId is required.",
    };
  }

  if (!isNonEmptyString(proof.requestId)) {
    return {
      valid: false,
      error:
        "authorityProof.requestId is required.",
    };
  }

  if (!isNonEmptyString(proof.nonce)) {
    return {
      valid: false,
      error: "authorityProof.nonce is required.",
    };
  }

  if (!isNonEmptyString(proof.issuedAt)) {
    return {
      valid: false,
      error:
        "authorityProof.issuedAt is required.",
    };
  }

  if (!isNonEmptyString(proof.expiresAt)) {
    return {
      valid: false,
      error:
        "authorityProof.expiresAt is required.",
    };
  }

  if (
    !isNonEmptyString(proof.signature) ||
    !/^[0-9a-fA-F]{128}$/.test(
      proof.signature,
    )
  ) {
    return {
      valid: false,
      error:
        "authorityProof.signature must be a 64-byte Ed25519 signature encoded as hex.",
    };
  }

  if (
    candidate.context !== undefined &&
    (
      typeof candidate.context !==
        "object" ||
      candidate.context === null ||
      Array.isArray(candidate.context)
    )
  ) {
    return {
      valid: false,
      error: "context must be an object.",
    };
  }

  if (
    candidate.evidence !== undefined &&
    (
      !Array.isArray(
        candidate.evidence,
      ) ||
      !candidate.evidence.every(
        isEvidence,
      )
    )
  ) {
    return {
      valid: false,
      error:
        "evidence must be an array of constitutional evidence objects.",
    };
  }

  /*
   * Signed fields are deliberately preserved
   * byte-semantically. Do not trim, normalize,
   * reorder, or rewrite them here.
   */
  return {
    valid: true,
    value: {
      intent: candidate.intent,
      authority: {
        actor: candidate.authority.actor,
        roles: candidate.authority.roles,
      },
      authorityProof: {
        keyId: proof.keyId,
        requestId: proof.requestId,
        nonce: proof.nonce,
        issuedAt: proof.issuedAt,
        expiresAt: proof.expiresAt,
        signature: proof.signature,
      },
      context: candidate.context ?? {},
      evidence: candidate.evidence ?? [],
    },
  };
}
