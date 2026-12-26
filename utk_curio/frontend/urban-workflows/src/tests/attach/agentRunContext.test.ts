jest.mock("../../registry/nodeRegistry", () => ({
  getPaletteNodeTypes: () => [
    { id: "curio.builtin/python-computation@1", label: "Python Computation" },
    { id: "curio.builtin/data-pool@1", label: "Data Pool" },
  ],
  tryGetNodeDescriptor: () => undefined,
}));

import {
  composeAgentRunContext,
  type AgentAttachment,
  type AgentCanvasState,
} from "../../services/agents";

/**
 * Grounded-context composer tests (memo dev/44): an attachment's context is
 * its declared reads, composed in order from the live canvas, byte for byte.
 * No agent is special-cased (the content writer's legacy Get Code framing left
 * with it: node content is the Node Builder's mode, composed server-side).
 * The dataflow's graph is no read a tab composes: the server adds it from the
 * dataflow as it is now (turns/canvas_context.py, test_graph_context.py).
 */

const attachment = (over: Partial<AgentAttachment>): AgentAttachment => ({
  attachmentId: "a1",
  coord: "agent.curio.researcher@1",
  target: { kind: "canvas" },
  sessionId: "s1",
  revision: 1,
  name: "X",
  category: "node",
  hooks: [],
  intent: null,
  intentEdited: false,
  title: null,
  titleEdited: false,
  ...over,
});

// Minimal live ReactFlow-shaped nodes — including an UNSAVED node (present on
// the canvas only, never persisted): the composer must still see it.
const nodes = [
  {
    id: "n1",
    type: "CODE",
    position: { x: 0, y: 0 },
    data: { nodeId: "n1", nodeType: "CODE", code: "print('old')", goal: "load the data" },
  },
  {
    id: "n2-unsaved",
    type: "CODE",
    position: { x: 10, y: 10 },
    data: { nodeId: "n2-unsaved", nodeType: "CODE", code: "", goal: "brand new" },
  },
];
const canvas = { nodes, edges: [], workflowName: "wf", workflowGoal: "analyze heat risk" };

describe("composeAgentRunContext (memo dev/44)", () => {
  it("a node attachment's content reads compose labeled fragments, byte for byte", () => {
    // The reads of the Node Builder's content mode, on a Node Builder attached
    // to a node: no coord is special-cased, so they compose like any agent's.
    const att = attachment({
      coord: "agent.curio.node-builder@1",
      target: { kind: "node", targetId: "n1" },
      reads: ["dataflowContext", "nodeId", "subtask", "workflowGoal"],
    });
    const context = composeAgentRunContext(att, canvas);
    // Each read's labeled line; dataflowContext is the server's.
    expect(context).toBe("Node ID: n1\nSubtask: load the data\nTask: analyze heat risk");
    // So no node's code, and no other node, rides it.
    expect(context).not.toContain("print('old')");
    expect(context).not.toContain("n2-unsaved");
  });

  it("generic reads compose labeled fragments in declared order", () => {
    const att = attachment({
      coord: "agent.curio.dataflow-reader@1",
      reads: ["dataflowContext", "workflowGoal", "nodeId", "mission"],
      target: { kind: "node", targetId: "n1" },
    });
    expect(composeAgentRunContext(att, canvas)).toBe(
      "Task: analyze heat risk\nNode ID: n1\nWorkflow: wf\nMission: analyze heat risk",
    );
  });

  it("node-scoped reads resolve from the attached node", () => {
    const att = attachment({
      coord: "agent.test.my-explainer@1",
      target: { kind: "node", targetId: "n1" },
      reads: ["nodeContext"],
    });
    const context = composeAgentRunContext(att, canvas)!;
    const payload = JSON.parse(context);
    expect(payload.id).toBe("n1");
    // dev/129 (porting dev/111): these were asserted only to EXIST, because
    // they were always "". They now carry the runtime summary.
    expect(payload).toHaveProperty("current_input");
    expect(payload).toHaveProperty("current_output");
    expect(payload.current_output).toContain("never-executed");
  });

  it("node-scoped reads are omitted for canvas attachments", () => {
    const att = attachment({
      coord: "agent.curio.dataflow-planner@1",
      target: { kind: "canvas" },
      reads: ["nodeContent", "nodeType", "currentTask"],
    });
    // currentTask has no chat-time source; node fields need a node target.
    expect(composeAgentRunContext(att, canvas)).toBeNull();
  });

  it("agents with no composable reads yield null", () => {
    const att = attachment({ reads: ["userMessage"] });
    expect(composeAgentRunContext(att, canvas)).toBeNull();
  });

  it("the Researcher sends its mission, and on a node that node's snapshot and last run", () => {
    // It explains and debugs, so it reads the dataflow beside what it is
    // attached to; the dataflow's graph, unsaved nodes included, is the
    // server's to add, so on the canvas the tab sends the mission alone.
    const reads = ["mission", "targetContext", "installedTemplates", "dataflowContext"];
    const onCanvas = composeAgentRunContext(attachment({ reads }), canvas);
    expect(onCanvas).toBe("Workflow: wf\nMission: analyze heat risk");
    // On a node: the mission, then the node with its code and what it
    // received and produced, and nothing of any other node.
    const onNode = composeAgentRunContext(
      attachment({ reads, target: { kind: "node", targetId: "n1" } }),
      canvas,
    )!;
    const lines = onNode.split("\n");
    expect(lines.slice(0, 2)).toEqual(["Workflow: wf", "Mission: analyze heat risk"]);
    expect(lines).toHaveLength(3);
    expect(lines[2].startsWith("Target node: ")).toBe(true);
    const snapshot = JSON.parse(lines[2].slice("Target node: ".length));
    expect(snapshot.id).toBe("n1");
    expect(snapshot.content).toBe("print('old')");
    expect(snapshot.current_output).toContain("never-executed");
    expect(onNode).not.toContain("n2-unsaved");
  });

  it("a canvas attachment that reads the dataflow alone sends nothing: the server adds its graph", () => {
    const att = attachment({ coord: "agent.test.my-reader@1", reads: ["dataflowContext"] });
    expect(composeAgentRunContext(att, canvas)).toBeNull();
    const builder = attachment({ coord: "agent.test.my-builder@1", reads: ["graphContext"] });
    expect(composeAgentRunContext(builder, canvas)).toBeNull();
  });
});

describe("composite producers (dev/67-2 — the composites stop running blind)", () => {
  const edges = [
    { id: "e1", source: "n1", target: "n2-unsaved", sourceHandle: "out", targetHandle: "in" },
  ];
  const wiredCanvas = { ...canvas, edges };

  it("Dataflow Builder composes its mission, no graph, and NO client template roster", () => {
    const att = attachment({
      coord: "agent.curio.dataflow-builder@1",
      target: { kind: "canvas" },
      reads: ["mission", "graphContext", "installedTemplates"],
    });
    const context = composeAgentRunContext(att, wiredCanvas);
    expect(context).toBe("Workflow: wf\nMission: analyze heat risk");
    // The full graph, edges included (the exact 67-0 complaint), is the
    // server's to add, from the dataflow as it is now, without the code.
    expect(context).not.toContain('"source":"n1"');
    expect(context).not.toContain("n2-unsaved");
    expect(context).not.toContain("print('old')");
    // The client-composed roster is RETIRED (memo dev/93 commit 4): the server
    // appends the authoritative "Available node templates" list to the same
    // run, and this one contradicted it — versioned ids against the server's
    // unversioned ones, and palette templates the project cannot instantiate.
    // A Dataflow Builder quoted an id from this list and was refused by the
    // plan validator. The declared read stays; it simply composes nothing.
    expect(context).not.toContain("Installed node templates:");
    // The other declared reads still compose, so dropping one fragment did not
    // take its neighbours with it.
    expect(context).toContain("Mission:");
  });

  it("Node Builder on a canvas target composes nothing: its targetContext is the server's graph", () => {
    const att = attachment({
      coord: "agent.curio.node-builder@1",
      target: { kind: "canvas" },
      reads: ["nodeIntent", "targetContext", "externalSelection", "connectionSide"],
    });
    // targetContext away from a node is the dataflow's graph, which the server
    // adds; nodeIntent has no node target; externalSelection names the asker's
    // live selections, and this canvas holds none; connectionSide names a side
    // only on a connection target.
    expect(composeAgentRunContext(att, wiredCanvas)).toBeNull();
  });

  it("Node Builder on a connection target names its two ends, and no more", () => {
    const att = attachment({
      coord: "agent.curio.node-builder@1",
      target: { kind: "connection", targetId: "e1" },
      reads: ["nodeIntent", "targetContext", "externalSelection", "connectionSide"],
    });
    expect(composeAgentRunContext(att, wiredCanvas)).toBe(
      "Connection: the output of node n1 into the input of node n2-unsaved",
    );
  });

  it("Node Builder on a node target composes the node snapshot + intent", () => {
    const att = attachment({
      coord: "agent.curio.node-builder@1",
      target: { kind: "node", targetId: "n1" },
      reads: ["nodeIntent", "targetContext"],
    });
    const context = composeAgentRunContext(att, wiredCanvas);
    expect(context).toContain("Node intent: load the data");
    expect(context).toContain("Target node:");
    expect(context).toContain("print('old')");
  });

  it("targetContext carries the node's live runtime state (dev/135)", () => {
    // The owner's `a29d1ad8`: the Node Builder attached to a node that was
    // visibly RED answered "since the node has never been executed…", because
    // targetContext sent {id, type, goal, content} and nothing else.
    const failing = {
      nodes: [
        {
          id: "n1",
          type: "VIS_VEGA",
          position: { x: 0, y: 0 },
          data: {
            nodeId: "n1",
            nodeType: "VIS_VEGA",
            goal: "rank neighborhoods",
            input: { dataType: "outputs", data: [] },
            output: {
              code: "error",
              content: "outputs is not a valid input type for the 2D Plot (Vega-Lite)",
            },
          },
        },
      ],
      edges: [],
      workflowName: "wf",
      workflowGoal: "analyze heat risk",
    };
    const att = attachment({
      coord: "agent.curio.node-builder@1",
      target: { kind: "node", targetId: "n1" },
      reads: ["targetContext"],
    });
    const context = composeAgentRunContext(att, failing);
    expect(context).toContain("Target node:");
    expect(context).toContain("current_output");
    expect(context).toContain("not a valid input type for the 2D Plot");
    // And what it received, which is the other half of the diagnosis.
    expect(context).toContain("current_input");
    expect(context).toContain("outputs");
  });

  it("a never-executed node still says so through targetContext", () => {
    const att = attachment({
      coord: "agent.curio.node-builder@1",
      target: { kind: "node", targetId: "n1" },
      reads: ["targetContext"],
    });
    const context = composeAgentRunContext(att, wiredCanvas);
    expect(context).toContain("never-executed");   // never fabricated
  });

  // What a node on the canvas received, as its two reads give it.
  const inputOf = (on: AgentCanvasState, read: "targetContext" | "nodeContext"): unknown => {
    const context = composeAgentRunContext(
      attachment({ target: { kind: "node", targetId: "n2-unsaved" }, reads: [read] }),
      on,
    )!;
    const payload = read === "targetContext" ? context.slice("Target node: ".length) : context;
    return JSON.parse(payload).current_input;
  };

  it("a node wired to one that has not run waits for input from it, through both node reads", () => {
    // 10-30, step 44's live runs: "no upstream input" read as a chart nothing
    // feeds, and the agent built a new loader for a chart wired to one.
    const waiting = "waiting for input: wired from node n1 (CODE), which has not run";
    expect(inputOf(wiredCanvas, "targetContext")).toBe(waiting);
    expect(inputOf(wiredCanvas, "nodeContext")).toBe(waiting);
  });

  it("a node wired from one that declares widgets names them, through both node reads", () => {
    // 11-04, the widgets skill's case 3 on Claude Haiku 5.5 and gemma4: told
    // only which node fed the factor, both models declared a second widget on
    // the reader instead of setting the one on the node wired in.
    const multiplier = {
      ...nodes[0],
      data: {
        ...nodes[0].data,
        widgets: [{ name: "number_multiplier", type: "number", label: "Number Multiplier", default: 10 }],
      },
    };
    const fed = { ...wiredCanvas, nodes: [multiplier, nodes[1]] };
    const waiting = "waiting for input: wired from node n1 (CODE; widgets number_multiplier), which has not run";
    expect(inputOf(fed, "targetContext")).toBe(waiting);
    expect(inputOf(fed, "nodeContext")).toBe(waiting);
  });

  it("a node wired twice from one node names it once", () => {
    const twice = {
      ...canvas,
      edges: [
        { id: "e1", source: "n1", target: "n2-unsaved", sourceHandle: "out", targetHandle: "in" },
        { id: "e2", source: "n1", target: "n2-unsaved", sourceHandle: "out", targetHandle: "in_1" },
      ],
    };
    expect(inputOf(twice, "targetContext")).toBe(
      "waiting for input: wired from node n1 (CODE), which has not run",
    );
  });

  it("a node wired to one that failed says it failed, not that it has not run", () => {
    const failed = {
      ...wiredCanvas,
      nodes: [
        { ...nodes[0], data: { ...nodes[0].data, output: { code: "error", content: "KeyError: 'a'" } } },
        nodes[1],
      ],
    };
    expect(inputOf(failed, "targetContext")).toBe(
      "waiting for input: wired from node n1 (CODE), which failed",
    );
  });

  it("a node joined to another only by an interaction edge still has no upstream input", () => {
    const joined = {
      ...canvas,
      edges: [
        {
          id: "i1",
          type: "BIDIRECTIONAL_EDGE",
          source: "n1",
          target: "n2-unsaved",
          sourceHandle: "in/out",
          targetHandle: "in/out",
        },
      ],
    };
    expect(inputOf(joined, "targetContext")).toBe("no upstream input");
  });

  it("a node that ran says what it received and what it made, through both node reads", () => {
    const made = { dataType: "dataframe", path: "art-1" };
    const ran = {
      ...wiredCanvas,
      nodes: [
        { ...nodes[0], data: { ...nodes[0].data, output: { code: "success", content: "Saved to file: art-1" } } },
        { ...nodes[1], data: { ...nodes[1].data, input: made, output: { code: "success", content: "" } } },
      ],
      outputs: [{ nodeId: "n1", output: made }, { nodeId: "n2-unsaved", output: made }],
    };
    for (const read of ["targetContext", "nodeContext"]) {
      const context = composeAgentRunContext(
        attachment({ target: { kind: "node", targetId: "n2-unsaved" }, reads: [read] }), ran,
      )!;
      const snapshot = JSON.parse(context.replace("Target node: ", ""));
      expect(snapshot.current_input).toBe("dataframe from artifact art-1");
      expect(snapshot.current_output).toBe("success: dataframe artifact art-1");
    }
  });

  it("an agent that reads the person's selections is told them on one line", () => {
    const selections = [{ node: "n1", field: "hour", rows: 2, keys: [8, "nine"] }];
    const att = attachment({ reads: ["externalSelection"] });
    expect(composeAgentRunContext(att, { ...canvas, selections })).toBe(
      'Selections in the user\'s views: [{"node":"n1","field":"hour","rows":2,"keys":[8,"nine"]}]',
    );
  });

  it("Dataset Finder gets at least the mission on a canvas target", () => {
    const att = attachment({
      coord: "agent.curio.dataset-finder@1",
      target: { kind: "canvas" },
      reads: ["mission", "nodeContext", "catalog"],
    });
    const context = composeAgentRunContext(att, wiredCanvas);
    expect(context).toContain("Mission: analyze heat risk");
    // catalog stays tool-served — never a context fragment.
    expect(context).not.toContain("catalog");
  });

  it("an empty canvas still yields null for mission-less reads (regression)", () => {
    const att = attachment({
      coord: "agent.curio.dataset-finder@1",
      reads: ["mission", "catalog"],
    });
    expect(
      composeAgentRunContext(att, { nodes: [], edges: [], workflowName: "", workflowGoal: "" }),
    ).toBeNull();
  });
});
