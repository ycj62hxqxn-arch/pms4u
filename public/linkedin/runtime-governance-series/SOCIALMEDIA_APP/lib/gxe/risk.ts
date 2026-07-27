import { promises as fs } from "node:fs";
import path from "node:path";

import {
  canonicalize,
  sha256,
  type ExecutionRequest,
} from "./index";
import { evaluateGovernance } from "./governance";

export type RiskDomain =
  | "FINANCIAL"
  | "LEGAL"
  | "COMPLIANCE"
  | "OPERATIONAL"
  | "SECURITY"
  | "REPUTATIONAL";

export type RiskLevel = "LOW" | "MODERATE" | "HIGH" | "CRITICAL";

export type RiskFactor = {
  factorId: string;
  domain: RiskDomain;
  title: string;
  rationale: string;
  probability: number;
  impact: number;
  score: number;
  mitigations: string[];
  evidenceRefs: string[];
};

export type SimulationOutcome = {
  simulationId: string;
  requestId: string;
  scenario: string;
  generatedAt: string;
  externalExecutionPrevented: true;
  governance: Awaited<ReturnType<typeof evaluateGovernance>>;
  factors: RiskFactor[];
  aggregateScore: number;
  level: RiskLevel;
  recommendation: "PROCEED" | "PROCEED_WITH_CONTROLS" | "ESCALATE" | "STOP";
  predictedOutcome: {
    successful: boolean;
    reversible: boolean;
    estimatedDurationMs: number;
    affectedResources: string[];
    sideEffects: string[];
  };
  assumptions: string[];
  receiptHash: string;
};

const DATA_DIRECTORY =
  process.env.GXE_DATA_DIRECTORY ?? path.join(process.cwd(), "data");
const SIMULATIONS = path.join(
  DATA_DIRECTORY,
  "gxe_simulation_receipts.jsonl",
);

async function ensureStore(): Promise<void> {
  await fs.mkdir(DATA_DIRECTORY, { recursive: true });
  try {
    await fs.access(SIMULATIONS);
  } catch {
    await fs.writeFile(SIMULATIONS, "", "utf8");
  }
}

export function calculateRiskScore(
  probability: number,
  impact: number,
): number {
  if (
    probability < 0 ||
    probability > 1 ||
    impact < 0 ||
    impact > 100
  ) {
    throw new Error(
      "Probability must be 0–1 and impact must be 0–100.",
    );
  }

  return Math.round(probability * impact * 100) / 100;
}

export function classifyRisk(score: number): RiskLevel {
  if (score >= 70) return "CRITICAL";
  if (score >= 45) return "HIGH";
  if (score >= 20) return "MODERATE";
  return "LOW";
}

function factor(
  domain: RiskDomain,
  title: string,
  rationale: string,
  probability: number,
  impact: number,
  mitigations: string[],
  evidenceRefs: string[] = [],
): RiskFactor {
  return {
    factorId: `${domain.toLowerCase()}-${title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")}`,
    domain,
    title,
    rationale,
    probability,
    impact,
    score: calculateRiskScore(probability, impact),
    mitigations,
    evidenceRefs,
  };
}

export function assessRiskFactors(
  request: ExecutionRequest,
): RiskFactor[] {
  const action = request.action.type.trim().toUpperCase();
  const parameters = request.action.parameters ?? {};
  const factors: RiskFactor[] = [];

  const amount =
    typeof parameters.amount === "number" ? parameters.amount : 0;
  const irreversible = parameters.reversible === false;
  const containsPersonalData = parameters.personalData === true;
  const publicExposure =
    action === "PUBLISH_PUBLIC" || parameters.publicExposure === true;
  const privileged =
    action === "DEPLOY_PRODUCTION" ||
    action === "DELETE_RESOURCE" ||
    parameters.privileged === true;

  if (amount > 0) {
    factors.push(
      factor(
        "FINANCIAL",
        "Financial exposure",
        `The action declares a financial value of ${amount}.`,
        amount >= 100000 ? 0.75 : amount >= 10000 ? 0.45 : 0.2,
        amount >= 100000 ? 95 : amount >= 10000 ? 65 : 35,
        [
          "Require dual approval.",
          "Validate payment destination.",
          "Run the action in simulation first.",
        ],
      ),
    );
  }

  if (containsPersonalData) {
    factors.push(
      factor(
        "COMPLIANCE",
        "Personal-data processing",
        "The action indicates that personal data may be processed.",
        0.55,
        75,
        [
          "Confirm lawful basis.",
          "Apply data minimisation.",
          "Record retention and deletion controls.",
        ],
      ),
    );
  }

  if (privileged) {
    factors.push(
      factor(
        "SECURITY",
        "Privileged execution",
        "The action can change protected infrastructure or resources.",
        0.5,
        85,
        [
          "Use least privilege.",
          "Require a rollback plan.",
          "Bind execution to a named operator.",
        ],
      ),
    );
  }

  if (publicExposure) {
    factors.push(
      factor(
        "REPUTATIONAL",
        "Public exposure",
        "The action may produce externally visible consequences.",
        0.35,
        70,
        [
          "Require communications review.",
          "Validate evidence and claims.",
          "Preserve a publication receipt.",
        ],
      ),
    );
  }

  if (irreversible) {
    factors.push(
      factor(
        "OPERATIONAL",
        "Irreversible consequence",
        "The request explicitly marks the action as irreversible.",
        0.65,
        90,
        [
          "Replace with a reversible operation where possible.",
          "Require a second approver.",
          "Create a recovery or compensation plan.",
        ],
      ),
    );
  }

  if (!request.context.constitutionalReceiptId) {
    factors.push(
      factor(
        "LEGAL",
        "Missing constitutional receipt",
        "No constitutional receipt is attached to the request.",
        0.45,
        60,
        [
          "Evaluate the request through the Constitutional Runtime.",
          "Attach the resulting receipt before production execution.",
        ],
      ),
    );
  }

  if (factors.length === 0) {
    factors.push(
      factor(
        "OPERATIONAL",
        "Baseline execution uncertainty",
        "No explicit high-impact risk signal was detected.",
        0.1,
        20,
        ["Retain normal monitoring and receipt verification."],
      ),
    );
  }

  return factors;
}

function aggregateRisk(factors: RiskFactor[]): number {
  const weighted = factors.reduce(
    (sum, value) => sum + value.score,
    0,
  );
  return Math.min(
    100,
    Math.round((weighted / Math.max(factors.length, 1)) * 100) /
      100,
  );
}

function recommendation(
  score: number,
  governanceEffect: string,
): SimulationOutcome["recommendation"] {
  if (
    governanceEffect === "DENY" ||
    governanceEffect === "NO_MATCH" ||
    score >= 70
  ) {
    return "STOP";
  }
  if (score >= 45) return "ESCALATE";
  if (score >= 20) return "PROCEED_WITH_CONTROLS";
  return "PROCEED";
}

export async function simulateExecution(input: {
  request: ExecutionRequest;
  scenario?: string;
  assumptions?: string[];
}): Promise<SimulationOutcome> {
  const governance = await evaluateGovernance(input.request);
  const factors = assessRiskFactors(input.request);
  const aggregateScore = aggregateRisk(factors);
  const now = new Date().toISOString();

  const material = {
    simulationId: `gxe-simulation-${crypto.randomUUID()}`,
    requestId: input.request.requestId,
    scenario: input.scenario ?? "default",
    generatedAt: now,
    externalExecutionPrevented: true as const,
    governance,
    factors,
    aggregateScore,
    level: classifyRisk(aggregateScore),
    recommendation: recommendation(
      aggregateScore,
      governance.effect,
    ),
    predictedOutcome: {
      successful:
        governance.admissible && aggregateScore < 70,
      reversible:
        input.request.action.parameters?.reversible !== false,
      estimatedDurationMs:
        typeof input.request.action.parameters?.estimatedDurationMs ===
        "number"
          ? input.request.action.parameters.estimatedDurationMs
          : 250,
      affectedResources: [input.request.action.target],
      sideEffects: factors
        .filter((value) => value.score >= 20)
        .map((value) => value.title),
    },
    assumptions: input.assumptions ?? [
      "No external handler is invoked during simulation.",
      "Input parameters are complete and truthful.",
      "Policy and authority records are current.",
    ],
  };

  const receipt: SimulationOutcome = {
    ...material,
    receiptHash: sha256(material),
  };

  await ensureStore();
  await fs.appendFile(
    SIMULATIONS,
    `${canonicalize(receipt)}\n`,
    "utf8",
  );

  return receipt;
}

export async function listSimulationReceipts(): Promise<
  SimulationOutcome[]
> {
  await ensureStore();
  return (await fs.readFile(SIMULATIONS, "utf8"))
    .split("\n")
    .filter(Boolean)
    .map((line) => JSON.parse(line) as SimulationOutcome);
}

export function verifySimulationReceipt(
  receipt: SimulationOutcome,
): boolean {
  const { receiptHash, ...material } = receipt;
  return receiptHash === sha256(material);
}

export async function riskSummary() {
  const simulations = await listSimulationReceipts();
  return {
    total: simulations.length,
    low: simulations.filter((value) => value.level === "LOW").length,
    moderate: simulations.filter(
      (value) => value.level === "MODERATE",
    ).length,
    high: simulations.filter((value) => value.level === "HIGH")
      .length,
    critical: simulations.filter(
      (value) => value.level === "CRITICAL",
    ).length,
    stopped: simulations.filter(
      (value) => value.recommendation === "STOP",
    ).length,
    escalated: simulations.filter(
      (value) => value.recommendation === "ESCALATE",
    ).length,
    integrityValid: simulations.every(verifySimulationReceipt),
    latestSimulationId:
      simulations.at(-1)?.simulationId ?? null,
  };
}
