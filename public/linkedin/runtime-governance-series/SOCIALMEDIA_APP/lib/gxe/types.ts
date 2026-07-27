export type GxeMode = "SIMULATION" | "PRODUCTION";
export type GxeDecision = "GO" | "STOP" | "HOLD" | "ESCALATE";
export type GxeStatus =
  | "DECIDED"
  | "EXECUTED"
  | "DENIED"
  | "HELD"
  | "ESCALATED"
  | "FAILED";

export type ExecutionRequest = {
  requestId: string;
  mode: GxeMode;
  action: {
    type: string;
    target: string;
    parameters?: Record<string, unknown>;
  };
  context: {
    actorId: string;
    actorRoles: string[];
    authorityScopes: string[];
    environment: string;
    constitutionalReceiptId?: string;
    kgeTraceId?: string;
    metadata?: Record<string, unknown>;
  };
  requestedAt: string;
};

export type ExecutionReceipt = {
  receiptId: string;
  request: ExecutionRequest;
  decision: {
    decision: GxeDecision;
    reasons: Array<{
      code: string;
      message: string;
      severity: "INFO" | "WARNING" | "CRITICAL";
    }>;
    evaluatedAt: string;
    policyVersion: string;
  };
  result: {
    executed: boolean;
    status: GxeStatus;
    output?: Record<string, unknown>;
    error?: string;
    startedAt?: string;
    completedAt?: string;
  };
  createdAt: string;
  previousReceiptHash: string | null;
  receiptHash: string;
};
