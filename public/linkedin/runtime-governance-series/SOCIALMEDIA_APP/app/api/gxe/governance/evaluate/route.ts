import { NextResponse } from "next/server";
import {
  createApproval,
  createAuthority,
  createDelegation,
  createOverride,
  createPolicy,
  decideApproval,
  evaluateGovernance,
  resolveAuthority,
} from "@/lib/gxe/governance";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  try {
    const body = await request.json();
    const operation = body.operation;

    const result =
      operation === "create-policy" ? await createPolicy(body.input) :
      operation === "create-authority" ? await createAuthority(body.input) :
      operation === "create-delegation" ? await createDelegation(body.input) :
      operation === "create-approval" ? await createApproval(body.input) :
      operation === "decide-approval" ? await decideApproval(body.approvalId, body.input) :
      operation === "create-override" ? await createOverride(body.input) :
      operation === "resolve-authority" ? await resolveAuthority(body.subjectId) :
      operation === "evaluate" ? await evaluateGovernance(body.request) :
      null;

    if (!result) {
      return NextResponse.json({ok: false, error: "Unknown operation."}, {status: 400});
    }
    return NextResponse.json({ok: true, result}, {status: 201});
  } catch (error) {
    return NextResponse.json(
      {ok: false, error: error instanceof Error ? error.message : "Governance operation failed."},
      {status: 400},
    );
  }
}
