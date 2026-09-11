import type {
  CKERNELHealth,
  ConstitutionalEvaluationRequest,
  ConstitutionalReceipt,
  ConstitutionalVerificationResult,
} from "./types";

const DEFAULT_CKERNEL_URL =
  "http://127.0.0.1:8080";

type CKERNELEnvironment = {
  CKERNEL_URL?: string;
  NODE_ENV?: string;
};

export class CKERNELClientError extends Error {
  constructor(
    message: string,
    public readonly status?: number,
    public readonly responseBody?: string,
  ) {
    super(message);
    this.name = "CKERNELClientError";
  }
}

export function resolveCKERNELBaseUrl(
  environment: CKERNELEnvironment = process.env,
): string {
  const configuredUrl =
    environment.CKERNEL_URL?.trim();

  if (
    environment.NODE_ENV === "production" &&
    !configuredUrl
  ) {
    throw new CKERNELClientError(
      "CKERNEL_URL is required in production.",
    );
  }

  const baseUrl =
    configuredUrl || DEFAULT_CKERNEL_URL;

  return baseUrl.replace(/\/+$/, "");
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(
    `${resolveCKERNELBaseUrl()}${path}`,
    {
      ...init,
      cache: "no-store",
      headers: {
        accept: "application/json",
        ...(init?.body
          ? {
              "content-type":
                "application/json",
            }
          : {}),
        ...init?.headers,
      },
    },
  );

  const body = await response.text();

  if (!response.ok) {
    throw new CKERNELClientError(
      `CKERNEL request failed with status ${response.status}`,
      response.status,
      body,
    );
  }

  try {
    return JSON.parse(body) as T;
  } catch {
    throw new CKERNELClientError(
      "CKERNEL returned invalid JSON",
      response.status,
      body,
    );
  }
}

export function evaluateConstitutionalRequest(
  requestBody: ConstitutionalEvaluationRequest,
): Promise<ConstitutionalReceipt> {
  return request<ConstitutionalReceipt>(
    "/v1/runtime/evaluate",
    {
      method: "POST",
      body: JSON.stringify(requestBody),
    },
  );
}

export function getCKERNELHealth(): Promise<CKERNELHealth> {
  return request<CKERNELHealth>(
    "/v1/system/health",
  );
}

export function verifyConstitutionalReceipt(
  receipt: ConstitutionalReceipt,
): Promise<ConstitutionalVerificationResult> {
  return request<ConstitutionalVerificationResult>(
    "/v1/runtime/verify",
    {
      method: "POST",
      body: JSON.stringify({ receipt }),
    },
  );
}

export function getConstitutionalReceipt(
  receiptId: string,
): Promise<ConstitutionalReceipt> {
  return request<ConstitutionalReceipt>(
    `/v1/runtime/receipt/${encodeURIComponent(
      receiptId,
    )}`,
  );
}
