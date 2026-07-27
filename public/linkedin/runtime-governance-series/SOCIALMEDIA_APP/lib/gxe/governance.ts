import { promises as fs } from "node:fs";
import path from "node:path";
import { createGxeId, sha256, canonicalize } from "./canonical";
import type { ExecutionRequest } from "./types";

export type PolicyEffect = "ALLOW" | "DENY" | "REQUIRE_APPROVAL";
export type GovernancePolicy = {
  policyId: string;
  name: string;
  version: number;
  status: "DRAFT" | "ACTIVE" | "INACTIVE" | "REVOKED";
  actionTypes: string[];
  environments: string[];
  requiredScopes: string[];
  effect: PolicyEffect;
  priority: number;
  requiredApprovals: number;
  validFrom: string;
  validUntil?: string;
  createdBy: string;
  createdAt: string;
};

export type AuthorityGrant = {
  authorityId: string;
  subjectId: string;
  scopes: string[];
  roles: string[];
  validFrom: string;
  validUntil?: string;
  revokedAt?: string;
  issuedBy: string;
  issuedAt: string;
};

export type Delegation = {
  delegationId: string;
  delegatorId: string;
  delegateId: string;
  scopes: string[];
  validFrom: string;
  validUntil: string;
  parentDelegationId?: string;
  nonTransferable: boolean;
  revokedAt?: string;
  createdAt: string;
};

export type Approval = {
  approvalId: string;
  executionRequestId: string;
  requestedBy: string;
  requiredApprovals: number;
  separationOfDuties: boolean;
  expiresAt: string;
  decisions: Array<{
    approverId: string;
    decision: "APPROVE" | "REJECT";
    rationale: string;
    decidedAt: string;
  }>;
  status: "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED";
  createdAt: string;
};

const dir = process.env.GXE_DATA_DIRECTORY ?? path.join(process.cwd(), "data");
const files = {
  policies: path.join(dir, "gxe_policies.jsonl"),
  authorities: path.join(dir, "gxe_authorities.jsonl"),
  delegations: path.join(dir, "gxe_delegations.jsonl"),
  approvals: path.join(dir, "gxe_approvals.jsonl"),
  overrides: path.join(dir, "gxe_overrides.jsonl"),
};

async function ensure(file: string) {
  await fs.mkdir(dir, { recursive: true });
  try { await fs.access(file); } catch { await fs.writeFile(file, ""); }
}

async function read<T>(file: string): Promise<T[]> {
  await ensure(file);
  const text = await fs.readFile(file, "utf8");
  return text.split("\n").filter(Boolean).map((line) => JSON.parse(line) as T);
}

async function append<T>(file: string, value: T): Promise<T> {
  await ensure(file);
  await fs.appendFile(file, canonicalize(value) + "\n");
  return value;
}

function latest<T>(values: T[], key: (value: T) => string): T[] {
  const map = new Map<string, T>();
  values.forEach((value) => map.set(key(value), value));
  return [...map.values()];
}

function active(from: string, until?: string, revoked?: string): boolean {
  const now = new Date();
  return !revoked && new Date(from) <= now && (!until || new Date(until) >= now);
}

export async function createPolicy(input: Omit<GovernancePolicy, "policyId"|"version"|"createdAt"> & {policyId?: string; version?: number}) {
  return append(files.policies, {
    ...input,
    policyId: input.policyId ?? createGxeId("gxe-policy"),
    version: input.version ?? 1,
    actionTypes: input.actionTypes.map((v) => v.toUpperCase()),
    environments: input.environments.map((v) => v.toLowerCase()),
    requiredScopes: [...new Set(input.requiredScopes)],
    createdAt: new Date().toISOString(),
  } satisfies GovernancePolicy);
}

export async function createAuthority(input: Omit<AuthorityGrant, "authorityId"|"issuedAt"> & {authorityId?: string}) {
  return append(files.authorities, {
    ...input,
    authorityId: input.authorityId ?? createGxeId("gxe-authority"),
    scopes: [...new Set(input.scopes)],
    issuedAt: new Date().toISOString(),
  } satisfies AuthorityGrant);
}

export async function createDelegation(input: Omit<Delegation, "delegationId"|"createdAt"> & {delegationId?: string}) {
  if (input.delegatorId === input.delegateId) throw new Error("Self-delegation is forbidden.");
  if (new Date(input.validUntil) <= new Date(input.validFrom)) throw new Error("Invalid delegation window.");
  return append(files.delegations, {
    ...input,
    delegationId: input.delegationId ?? createGxeId("gxe-delegation"),
    scopes: [...new Set(input.scopes)],
    createdAt: new Date().toISOString(),
  } satisfies Delegation);
}

export async function createApproval(input: Omit<Approval, "approvalId"|"status"|"decisions"|"createdAt"> & {approvalId?: string}) {
  if (input.requiredApprovals < 1) throw new Error("At least one approval is required.");
  return append(files.approvals, {
    ...input,
    approvalId: input.approvalId ?? createGxeId("gxe-approval"),
    status: "PENDING",
    decisions: [],
    createdAt: new Date().toISOString(),
  } satisfies Approval);
}

export async function decideApproval(approvalId: string, input: Approval["decisions"][number]) {
  const approvals = latest(await read<Approval>(files.approvals), (v) => v.approvalId);
  const current = approvals.find((v) => v.approvalId === approvalId);
  if (!current) throw new Error("Approval not found.");
  if (current.status !== "PENDING") throw new Error("Approval is not pending.");
  if (current.separationOfDuties && current.requestedBy === input.approverId) throw new Error("Separation of duties prevents self-approval.");
  if (current.decisions.some((v) => v.approverId === input.approverId)) throw new Error("Approver already decided.");

  const decisions = [...current.decisions, input];
  const status = decisions.some((v) => v.decision === "REJECT")
    ? "REJECTED"
    : decisions.filter((v) => v.decision === "APPROVE").length >= current.requiredApprovals
      ? "APPROVED"
      : "PENDING";

  return append(files.approvals, {...current, decisions, status} satisfies Approval);
}

export async function resolveAuthority(subjectId: string) {
  const authorities = latest(await read<AuthorityGrant>(files.authorities), (v) => v.authorityId)
    .filter((v) => v.subjectId === subjectId && active(v.validFrom, v.validUntil, v.revokedAt));
  const delegations = latest(await read<Delegation>(files.delegations), (v) => v.delegationId)
    .filter((v) => v.delegateId === subjectId && active(v.validFrom, v.validUntil, v.revokedAt));
  return {
    subjectId,
    valid: authorities.length + delegations.length > 0,
    effectiveScopes: [...new Set([...authorities.flatMap((v) => v.scopes), ...delegations.flatMap((v) => v.scopes)])].sort(),
    authorityIds: authorities.map((v) => v.authorityId),
    delegationIds: delegations.map((v) => v.delegationId),
  };
}

export async function evaluateGovernance(request: ExecutionRequest) {
  const policies = latest(await read<GovernancePolicy>(files.policies), (v) => v.policyId)
    .filter((v) => v.status === "ACTIVE" && active(v.validFrom, v.validUntil))
    .filter((v) => v.actionTypes.includes("*") || v.actionTypes.includes(request.action.type.toUpperCase()))
    .filter((v) => v.environments.includes("*") || v.environments.includes(request.context.environment.toLowerCase()))
    .sort((a, b) => b.priority - a.priority);

  const authority = await resolveAuthority(request.context.actorId);
  const policy = policies[0] ?? null;
  const scopes = new Set([...request.context.authorityScopes, ...authority.effectiveScopes]);
  const missingScopes = policy ? policy.requiredScopes.filter((scope) => !scopes.has(scope)) : [];

  const effect: PolicyEffect | "NO_MATCH" =
    !policy ? "NO_MATCH" : missingScopes.length ? "DENY" : policy.effect;

  return {
    authority,
    matchedPolicies: policies,
    decisivePolicy: policy,
    effect,
    requiresApproval: effect === "REQUIRE_APPROVAL",
    admissible: authority.valid && (effect === "ALLOW" || effect === "REQUIRE_APPROVAL"),
    reasons: !policy
      ? ["No active policy matched."]
      : missingScopes.length
        ? [`Missing scopes: ${missingScopes.join(", ")}`]
        : [`Matched ${policy.name} v${policy.version}.`],
  };
}

export async function createOverride(input: {
  executionRequestId: string;
  policyId: string;
  requestedBy: string;
  approvedBy: string[];
  justification: string;
  evidenceRefs: string[];
  expiresAt: string;
}) {
  if (!input.justification.trim()) throw new Error("Override justification is required.");
  if (!input.evidenceRefs.length) throw new Error("Override evidence is required.");
  if (!input.approvedBy.length) throw new Error("Override approval is required.");
  const material = {...input, overrideId: createGxeId("gxe-override"), createdAt: new Date().toISOString()};
  return append(files.overrides, {...material, receiptHash: sha256(material)});
}

export async function governanceSummary() {
  const [policies, authorities, delegations, approvals, overrides] = await Promise.all([
    read<GovernancePolicy>(files.policies),
    read<AuthorityGrant>(files.authorities),
    read<Delegation>(files.delegations),
    read<Approval>(files.approvals),
    read<Record<string, unknown>>(files.overrides),
  ]);
  return {policies, authorities, delegations, approvals, overrides};
}
