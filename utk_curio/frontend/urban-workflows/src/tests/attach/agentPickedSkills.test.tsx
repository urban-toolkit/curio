import React from "react";
import { act, render, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

/**
 * Before a chat answers a person's message, its own model picks the skills the
 * message needs, and the run's record keeps them (`pins.skills.picked`). With
 * Show run details, the line under the reply names them after those the
 * message asked for, and says "Picked for this message" on hover. A reply that
 * just streamed in names them as the saved one does.
 */

const mockRunAttachmentStream = jest.fn();
jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: {
    runAttachmentStream: (...args: unknown[]) => mockRunAttachmentStream(...args),
    getSession: jest.fn(),
  },
}));

// The turn's cards reach the flow provider's module graph, as in agentReplySkills.test.tsx.
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ runAllNodes: jest.fn(), projectDirty: false }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));

import { AgentTurn } from "../../components/agents/attach/chat/AgentTurn";
import { useAgentSession } from "../../providers/agents/useAgentSession";
import type { AgentAttachment, AgentAttachmentsState, AgentSessionTurn } from "../../services/agents";
import { skillsUsedBy } from "../../services/agents/agentSkills";
import { getByTooltip } from "../_support/tooltips";

const PICKED = "Picked for this message";

const attachment: AgentAttachment = {
  attachmentId: "a1",
  coord: "agent.curio.node-builder@1",
  target: { kind: "canvas" },
  sessionId: "s1",
  revision: 1,
  name: "Node Builder",
  category: "node",
  hooks: ["node"],
  intent: null,
  intentEdited: false,
  title: "Chart",
  titleEdited: false,
};

const skills = {
  catalog: ["reuse-first", "map-edits", "scenarios", "widgets", "dashboards", "provenance"],
  handed: ["reuse-first"],
  named: ["map-edits"],
  asked: ["scenarios"],
  picked: ["widgets", "dashboards"],
  kept: ["provenance"],
};

function renderTurn(turn: AgentSessionTurn) {
  return render(
    <MemoryRouter>
      <AgentTurn
        turn={turn}
        attachment={attachment}
        tint=""
        meta={null}
        actions={{ onComposePrompt: jest.fn(), beginPackageReview: jest.fn() }}
        runDetails
      />
    </MemoryRouter>,
  );
}

const line = () => document.querySelector('[data-curio-reply-skills="true"]');

it("lists what the model picked after what the message asked for, each skill once", () => {
  const used = skillsUsedBy({
    executionId: "e1", usage: null, status: "ok", pins: { skills: { ...skills, picked: ["widgets", "scenarios"] } },
    skillsLoaded: ["dashboards", "widgets"],
  });
  expect(used).toEqual([
    { name: "reuse-first", use: "handed" },
    { name: "map-edits", use: "named" },
    { name: "scenarios", use: "asked" },
    { name: "widgets", use: "picked" },
    { name: "provenance", use: "kept" },
    { name: "dashboards", use: "loaded" },
  ]);
});

it("names a picked skill in the line under the reply, and says so on hover", () => {
  renderTurn({
    role: "agent",
    text: "Done.",
    execution: { executionId: "e1", usage: null, status: "ok", pins: { skills: { ...skills, picked: ["widgets"] } } },
  });
  expect(line()?.textContent).toBe("skills reuse-first, map-edits, scenarios, widgets, provenance");
  expect(getByTooltip(document.body, PICKED)).toHaveTextContent("widgets");
});

it("keeps what was picked for a reply that just streamed in, as the saved turn does", async () => {
  mockRunAttachmentStream.mockImplementation(
    async (_pid: string, _aid: string, _message: string, onDelta: (text: string) => void) => {
      onDelta("Done.");
      return {
        reply: "Done.", executionId: "e2", usage: { inputTokens: 1, outputTokens: 1 }, durationMs: 5,
        skills: { handed: ["reuse-first"], picked: ["widgets"] },
      };
    },
  );
  const state = {
    attachments: [attachment],
    busy: false,
    error: null,
    reload: jest.fn(() => Promise.resolve()),
    attach: jest.fn(),
    detach: jest.fn(),
    run: jest.fn(),
  } as unknown as AgentAttachmentsState;
  const { result } = renderHook(() => useAgentSession("p1", state));
  await act(async () => {
    await result.current.sendMessage("a1", "Make the 10 in this node a slider");
  });
  const reply = result.current.transcripts.a1[1];
  expect(reply.execution?.pins?.skills).toEqual({ handed: ["reuse-first"], picked: ["widgets"] });
  renderTurn(reply);
  expect(line()?.textContent).toBe("skills reuse-first, widgets");
  expect(getByTooltip(document.body, PICKED)).toHaveTextContent("widgets");
});
