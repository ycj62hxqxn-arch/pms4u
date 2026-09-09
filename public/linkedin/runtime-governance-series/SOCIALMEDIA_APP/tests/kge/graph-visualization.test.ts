import assert from "node:assert/strict";
import test from "node:test";

import type { KnowledgeGraph } from "../../lib/kge/graph";
import {
  buildDeterministicLayout,
  findShortestKnowledgePath,
  graphToGraphML,
  graphToMermaid,
} from "../../lib/kge/visualization";

const graph: KnowledgeGraph = {
  nodes: [
    {
      id: "claim",
      objectId: "claim",
      type: "CLAIM",
      label: "Claim",
      metadata: {},
    },
    {
      id: "evidence",
      objectId: "evidence",
      type: "EVIDENCE",
      label: "Evidence",
      metadata: {},
    },
    {
      id: "verifier",
      objectId: "verifier",
      type: "VERIFIER",
      label: "Verifier",
      metadata: {},
    },
  ],
  relations: [
    {
      id: "r1",
      type: "SUPPORTS",
      sourceNodeId: "evidence",
      targetNodeId: "claim",
      confidence: 0.9,
      createdBy: "test",
      createdAt: "2026-01-01T00:00:00.000Z",
      metadata: {},
    },
    {
      id: "r2",
      type: "VERIFIED_BY",
      sourceNodeId: "evidence",
      targetNodeId: "verifier",
      confidence: 0.8,
      createdBy: "test",
      createdAt: "2026-01-01T00:00:00.000Z",
      metadata: {},
    },
  ],
};

test("graph layout is deterministic", () => {
  assert.deepEqual(
    buildDeterministicLayout(graph),
    buildDeterministicLayout(graph),
  );
});

test("path finder returns relation path", () => {
  const path = findShortestKnowledgePath(graph, "claim", "verifier");

  assert.deepEqual(path?.nodeIds, [
    "claim",
    "evidence",
    "verifier",
  ]);

  assert.deepEqual(path?.relationIds, ["r1", "r2"]);
});

test("exports contain graph structure", () => {
  assert.match(graphToMermaid(graph), /SUPPORTS/);
  assert.match(graphToGraphML(graph), /<graphml/);
});