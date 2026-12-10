/**
 * A tab sends no dataflow beside a chat message. The dataflow's graph a chat
 * reads is the server's, read from the dataflow as it is now with each node's
 * code left out (turns/canvas_context.py), and an agent reads a node's code
 * with node.read. So what a tab composes for each shipped agent, on each
 * target it attaches to, holds no whole dataflow, and no code but that of the
 * node it is attached to.
 */
jest.mock("../../registry/nodeRegistry", () => ({
  getPaletteNodeTypes: () => [],
  tryGetNodeDescriptor: () => undefined,
}));

import * as fs from "fs";
import * as path from "path";

import { composeAgentRunContext, type AgentAttachment } from "../../services/agents";
import { REPO_ROOT } from "../_support/workflowPaths";

type Shipped = { coord: string; reads: string[]; targets: AgentAttachment["target"]["kind"][] };

/** Each shipped agent's chat reads and the targets it attaches to, as its
 *  manifest declares them (the server lists the reads on its attachments). */
function shippedAgents(): Shipped[] {
  const root = path.join(REPO_ROOT, "agents");
  return fs.readdirSync(root).sort().flatMap((folder) => {
    const file = path.join(root, folder, "manifest.json");
    if (!fs.existsSync(file)) return [];
    const manifest = JSON.parse(fs.readFileSync(file, "utf8"));
    const reads = manifest.inputs?.reads;
    if (!Array.isArray(reads) || reads.length === 0) return [];
    const targets = (manifest.compatibleTargets ?? []).map((target: { kind: string }) => target.kind);
    return [{ coord: folder, reads, targets }];
  });
}

const LOADER_CODE = "parcels = load_parcels()  # only in the loader";
const CHART_CODE = "chart = draw_bars(parcels)  # only in the chart";

const canvas = {
  nodes: [
    {
      id: "loader",
      type: "CODE",
      position: { x: 0, y: 0 },
      data: { nodeId: "loader", nodeType: "CODE", code: LOADER_CODE, goal: "load the parcels" },
    },
    {
      id: "chart",
      type: "CODE",
      position: { x: 400, y: 0 },
      data: { nodeId: "chart", nodeType: "CODE", code: CHART_CODE, goal: "chart the parcels" },
    },
  ],
  edges: [{ id: "loader-chart", source: "loader", target: "chart", sourceHandle: "out", targetHandle: "in" }],
  workflowName: "Parcels",
  workflowGoal: "chart the parcels",
};

/** The target of *kind*: the chart node, the connection into it, or the canvas. */
function targetOf(kind: Shipped["targets"][number]): AgentAttachment["target"] {
  if (kind === "node") return { kind: "node", targetId: "chart" };
  if (kind === "connection") return { kind: "connection", targetId: "loader-chart" };
  return { kind: "canvas" };
}

function attachment(agent: Shipped, target: AgentAttachment["target"]): AgentAttachment {
  return {
    attachmentId: "a1",
    coord: agent.coord,
    target,
    sessionId: "s1",
    revision: 1,
    name: agent.coord,
    category: "node",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
    reads: agent.reads,
  };
}

const agents = shippedAgents();
const cases = agents.flatMap((agent) => agent.targets.map((kind) => [agent.coord, kind, agent] as const));

describe("a tab sends no dataflow beside a chat message", () => {
  test("reads every shipped agent that reads the dataflow, on each of its targets", () => {
    // A guard on the guard: a listing that stopped short would pass.
    const graphReaders = agents
      .filter((agent) => agent.reads.some((read) => ["graphContext", "dataflowContext", "targetContext"].includes(read)))
      .map((agent) => agent.coord);
    expect(graphReaders).toEqual(
      expect.arrayContaining([
        "agent.curio.dataflow-builder@1",
        "agent.curio.dataflow-reader@1",
        "agent.curio.researcher@1",
        "agent.curio.node-builder@1",
      ]),
    );
    expect(cases.map(([, kind]) => kind)).toEqual(expect.arrayContaining(["canvas", "node", "connection"]));
  });

  test.each(cases)("%s on its %s target", (_coord, kind, agent) => {
    const context = composeAgentRunContext(attachment(agent, targetOf(kind)), canvas) ?? "";
    // No whole dataflow, as an older tab sent it.
    expect(context).not.toContain("Current Trill");
    expect(context).not.toContain('"nodes":');
    expect(context).not.toContain('"edges":');
    // No code of a node the agent is not attached to.
    expect(context).not.toContain(LOADER_CODE);
    if (kind !== "node") expect(context).not.toContain(CHART_CODE);
  });
});
