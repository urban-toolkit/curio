/**
 * The upstream rule, run on the cases in services/agents/upstreamWait.cases.json
 * through the dock's own reader (`upstreamWaitOf`, services/agents/planBuild.ts)
 * and the tooltip that names its wait (`upstreamWaitHint`).
 * backend/tests/test_agents/test_solve_waits_upstream.py runs the same file
 * through the server's twin (agents/domain/upstream_wait.py), which a Solve of
 * the whole plan reads before it asks a node's builder for code: the plan
 * card's rows, Solve this node and the Solve hold the same nodes back, for the
 * same node upstream, in the same words.
 */
import fs from "fs";
import path from "path";

import { upstreamWaitHint, upstreamWaitOf, type UpstreamGraph, type UpstreamWait } from "../../services/agents/planBuild";

interface UpstreamCase {
  name: string;
  nodeId: string;
  nodes: UpstreamGraph["nodes"];
  edges: UpstreamGraph["edges"];
  waitingForSource: string[];
  alsoWaiting?: string[];
  wait: UpstreamWait | null;
  hint?: string;
}

const CASES: UpstreamCase[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../services/agents/upstreamWait.cases.json"), "utf8"),
).cases;

test("the file holds the cases", () => {
  expect(CASES.length).toBeGreaterThan(10);
});

test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
  const graph: UpstreamGraph = { nodes: c.nodes, edges: c.edges, waitingForSource: c.waitingForSource };
  const wait = upstreamWaitOf(c.nodeId, graph, c.alsoWaiting ?? []);
  expect(wait).toEqual(c.wait);
  if (wait) expect(upstreamWaitHint(wait)).toBe(c.hint);
});
