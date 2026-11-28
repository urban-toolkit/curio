import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

/**
 * A reply as the boards draw it (fix rounds 3 and 4 of #1654):
 * - a Dataset Finder's candidates are left out of its reply only when a card
 *   shows them, in its chat or, as the server says, in another chat's; with no
 *   card, the reply stays whole (board F4);
 * - a call the server marks as written as text and not run (`callNotRun`) is
 *   not drawn, and the chat says it did not run (board F4); a call quoted in
 *   a reply the server did not mark is drawn as written;
 * - with Show run details on, a reply's skills, time, tokens and tools are one
 *   line (board S02-details).
 */

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ playAllNodes: jest.fn(), projectDirty: false }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));

import { AgentChatPanel } from "../../components/agents/attach/AgentChatPanel";
import type { AgentAttachment, AgentSessionTurn } from "../../services/agents";

const agent = (over: Record<string, unknown> = {}) =>
  ({
    attachmentId: "a1",
    coord: "agent.curio.node-builder@1",
    target: { kind: "canvas" },
    sessionId: "s1",
    revision: 1,
    name: "Node Builder",
    category: "node",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
    ...over,
  }) as unknown as AgentAttachment;

const FINDER = agent({
  attachmentId: "att-df",
  coord: "agent.curio.dataset-finder@1",
  target: { kind: "node", targetId: "n1" },
  name: "Dataset Finder",
  category: "data",
  capabilities: ["dataset.discover", "dataset.select"],
});

function renderChat(
  attachment: AgentAttachment,
  turns: AgentSessionTurn[],
  overrides: Partial<React.ComponentProps<typeof AgentChatPanel>> = {},
) {
  return render(
    <AgentChatPanel
      attachment={attachment}
      turns={turns}
      onSend={jest.fn().mockResolvedValue(undefined)}
      onClose={jest.fn()}
      targetName="Load boundaries"
      {...overrides}
    />,
    { wrapper: MemoryRouter },
  );
}

const reply = (text: string, extra: Record<string, unknown> = {}) =>
  ({ role: "agent", text, ...extra }) as unknown as AgentSessionTurn;
const agentRows = () => document.querySelectorAll(".agentRow");

const PROSE = "The Data Catalog holds no boundaries; the rows below are what the portals hold.";
const BLOCK = JSON.stringify(
  {
    datasetCandidates: {
      lanes: { external: [{ name: "Chicago context", sourceType: "portal", url: "https://data.example.org/c" }], catalog: [] },
    },
  },
  null,
  2,
);

describe("a Finder's candidates are left out only where a card shows them", () => {
  it("draws a reply that was only its candidates when no card shows them", () => {
    renderChat(FINDER, [reply(BLOCK)]);
    expect(agentRows()).toHaveLength(1);
    expect(document.body.textContent).toContain("Chicago context");
  });

  it("draws the candidates a reply printed in a fence when no card shows them", () => {
    renderChat(FINDER, [reply(`${PROSE}\n\n\`\`\`curio.v1\n${BLOCK}\n\`\`\``)]);
    expect(screen.getByText(PROSE)).toBeInTheDocument();
    expect(document.body.textContent).toContain("datasetCandidates");
  });

  it("leaves them out where the server says another chat's card shows them, and says which chat", () => {
    const WHERE = "I found 1 candidate; it is in the Node Builder's chat to pick from.";
    renderChat(FINDER, [
      reply(`${PROSE}\n\n\`\`\`curio.v1\n${BLOCK}\n\`\`\``),
      reply(WHERE, { content: [{ type: "candidatesElsewhere", attachmentId: "att-nb" }] }),
    ]);
    expect(screen.getByText(PROSE)).toBeInTheDocument();
    expect(screen.getByText(WHERE)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("datasetCandidates");
  });

  const WHERE = "I found 1 candidate; it is in the Node Builder's chat to pick from.";

  it("draws the reply whole, and says nothing of the other chat, once the server says its card is gone", () => {
    renderChat(FINDER, [
      reply(`${PROSE}\n\n\`\`\`curio.v1\n${BLOCK}\n\`\`\``),
      reply(WHERE, { content: [{ type: "candidatesElsewhere", attachmentId: "att-nb", gone: true }] }),
    ]);
    expect(document.body.textContent).toContain("datasetCandidates");
    expect(screen.queryByText(WHERE)).toBeNull();
  });

  it("draws the reply whole, and says nothing of the other chat, once that chat's agent is no longer attached", () => {
    renderChat(
      FINDER,
      [
        reply(`${PROSE}\n\n\`\`\`curio.v1\n${BLOCK}\n\`\`\``),
        reply(WHERE, { content: [{ type: "candidatesElsewhere", attachmentId: "att-nb" }] }),
      ],
      { delegateExists: (id: string) => id !== "att-nb" },
    );
    expect(document.body.textContent).toContain("datasetCandidates");
    expect(screen.queryByText(WHERE)).toBeNull();
  });
});

/** The mark the server puts on a turn whose words keep a call it did not run. */
const NOT_RUN = (tools: string[]) => ({ content: [{ type: "callNotRun", tools }] });

describe("a call the server says did not run is left out, and said; a quoted one is drawn", () => {
  const CALLS = [
    ["a request block", '{"toolRequest": {"tool": "web.search", "params": "heat"}}', ["web.search"]],
    ["a delegation block", '{"delegateRequest": {"capability": "dataset.discover", "inputs": 3}}', ["dataset.discover"]],
    ["a bare call", '{"tool": "web.search", "params": {"query": "heat"}}', ["web.search"]],
  ] as const;

  it.each(CALLS)("draws the words around %s it marks, says the call did not run, and draws not the call", (_what, call, tools) => {
    renderChat(agent(), [reply(`I would search first.\n\n\`\`\`curio.v1\n${call}\n\`\`\``, NOT_RUN([...tools]))]);
    expect(screen.getByText("I would search first.")).toBeInTheDocument();
    expect(screen.getByText("Its reply held a tool call written as text, which did not run.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/"(?:tool|toolRequest|delegateRequest)"/);
  });

  it("says, in place of a reply that was only a marked call, that the call did not run", () => {
    renderChat(agent(), [
      reply('```curio.v1\n{"toolRequest": {"tool": "web.search", "params": "heat"}}\n```', NOT_RUN(["web.search"])),
    ]);
    expect(agentRows()).toHaveLength(1);
    expect(screen.getByText("Its reply was a tool call written as text, which did not run.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/"(?:tool|toolRequest|delegateRequest)"/);
  });

  it.each(CALLS)("draws %s quoted in a reply the server did not mark, as written", (_what, call) => {
    renderChat(agent(), [reply(`A call reads so:\n\n\`\`\`json\n${call}\n\`\`\``)]);
    expect(screen.getByText(/^A call reads so:/)).toBeInTheDocument();
    expect(document.body.textContent).toContain(call);
    expect(screen.queryByText(/did not run/)).toBeNull();
  });

  it("draws a quoted call in a marked reply as written, and leaves out only the call at its end", () => {
    const quoted = '{"tool": "web.search", "params": {"query": "heat"}}';
    renderChat(agent(), [
      reply(
        `A call reads so:\n\n\`\`\`json\n${quoted}\n\`\`\`\n\n\`\`\`curio.v1\n{"toolRequest": {"tool": "web.search", "params": "heat"}}\n\`\`\``,
        NOT_RUN(["web.search"]),
      ),
    ]);
    expect(document.body.textContent).toContain(quoted);
    expect(document.body.textContent).not.toContain('"toolRequest"');
    expect(screen.getByText("Its reply held a tool call written as text, which did not run.")).toBeInTheDocument();
  });

  it("counts the calls it says did not run", () => {
    const search = '```curio.v1\n{"toolRequest": {"tool": "web.search", "params": "heat"}}\n```';
    const create = '```curio.v1\n{"toolRequest": {"tool": "node.create", "params": "a node"}}\n```';
    renderChat(agent(), [
      reply(`I would search, then add a node.\n\n${search}\n\n${create}`, NOT_RUN(["web.search", "node.create"])),
      reply(`${search}\n\n${create}`, NOT_RUN(["web.search", "node.create"])),
    ]);
    expect(screen.getByText("Its reply held 2 tool calls written as text, which did not run.")).toBeInTheDocument();
    expect(screen.getByText("Its reply was 2 tool calls written as text, which did not run.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/"toolRequest"/);
  });

  it("leaves out a marked call the reply's cut left open, and says it did not run", () => {
    renderChat(agent(), [reply('Reading it.\n\n```curio.v1\n{"toolRequest": {"tool": "dataflow.re', NOT_RUN([]))]);
    expect(screen.getByText("Reading it.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/toolRequest|dataflow\.re/);
    expect(screen.getByText("Its reply held a tool call written as text, which did not run.")).toBeInTheDocument();
  });

  it("draws any other JSON as it is", () => {
    renderChat(agent(), [reply('The columns:\n\n```json\n{"columns": ["area", "geometry"]}\n```')]);
    expect(document.body.textContent).toContain('"columns"');
  });
});

describe("Show run details draws a reply's run as one line", () => {
  const ran = reply("I planned 3 nodes.", {
    execution: {
      executionId: "e-ran",
      usage: { inputTokens: 36104, outputTokens: 2211 },
      status: "ok",
      durationMs: 14000,
      pins: { skills: { handed: ["reuse-first"] } },
      toolCalls: [
        { tool: "dataflow.read", status: "ok" },
        { tool: "catalog.search", status: "ok" },
        { tool: "dataflow.read", status: "ok" },
        { tool: "dataflow.plan.write", status: "applied" },
      ],
      skillsLoaded: ["data-sources"],
    },
  });

  it("says its skills, its time and tokens, and its tools on one line, as board S02-details does", () => {
    renderChat(agent(), [reply("Map the libraries.", { role: "user" }), ran]);
    fireEvent.click(screen.getByRole("button", { name: /^More/ }));
    fireEvent.click(
      within(screen.getByRole("menu", { name: "Chat menu" })).getByRole("menuitemcheckbox", { name: /^Show run details/ }),
    );
    expect(document.querySelector('[data-curio-run-details="true"]')).toHaveTextContent(
      /^skills reuse-first, data-sources · 14s · 38\.3k tokens \(36,104 in, 2,211 out\) · tools dataflow\.read, catalog\.search, dataflow\.plan\.write$/,
    );
  });
});
