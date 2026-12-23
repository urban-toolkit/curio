/**
 * Unit tests for the /api/agents client. `apiFetch` is mocked so each method's
 * URL / verb / body / param-escaping is asserted without a real request.
 */

jest.mock("../../utils/authApi", () => ({
  apiFetch: jest.fn(() => Promise.resolve({ agents: [] })),
  getToken: jest.fn(),
}));

import { apiFetch } from "../../utils/authApi";
import { agentsApi } from "../../services/agents";

const mockFetch = apiFetch as jest.Mock;

beforeEach(() => mockFetch.mockClear());

describe("agentsApi", () => {
  it("catalog() hits the global catalog, with optional projectId", () => {
    agentsApi.catalog();
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/catalog");
    agentsApi.catalog("proj 1");
    expect(mockFetch).toHaveBeenLastCalledWith("/api/agents/catalog?projectId=proj%201");
  });

  it("listImports() GETs the My imports scope", () => {
    agentsApi.listImports();
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/imports");
  });

  it("import() POSTs the coord", () => {
    agentsApi.import("agent.test.my-explainer@1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/imports", {
      method: "POST",
      body: JSON.stringify({ coord: "agent.test.my-explainer@1" }),
    });
  });

  it("removeImport() DELETEs an escaped coord", () => {
    agentsApi.removeImport("agent.test.my-explainer@1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/imports/agent.test.my-explainer%401",
      { method: "DELETE" },
    );
  });

  it("listProjectAgents() GETs the project scope", () => {
    agentsApi.listProjectAgents("p1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1");
  });

  it("installToProject() POSTs the coord to the install path", () => {
    agentsApi.installToProject("p1", "agent.curio.researcher@1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/install", {
      method: "POST",
      body: JSON.stringify({ coord: "agent.curio.researcher@1" }),
    });
  });

  it("uninstallFromProject() DELETEs the escaped coord under the project", () => {
    agentsApi.uninstallFromProject("p1", "agent.curio.researcher@1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/agent.curio.researcher%401",
      { method: "DELETE" },
    );
  });

  it("publish() POSTs the coord to publications", () => {
    agentsApi.publish("agent.test.my-custom@1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/publications", {
      method: "POST",
      body: JSON.stringify({ coord: "agent.test.my-custom@1" }),
    });
  });

  it("unpublish() DELETEs the escaped coord under publications", () => {
    agentsApi.unpublish("agent.test.my-custom@1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/publications/agent.test.my-custom%401", {
      method: "DELETE",
    });
  });

  it("listAttachments() GETs the project attachments", () => {
    agentsApi.listAttachments("p1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments");
  });

  it("attach() POSTs coord + target", () => {
    agentsApi.attach("p1", "agent.test.my-explainer@1", { kind: "canvas" });
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments", {
      method: "POST",
      body: JSON.stringify({ coord: "agent.test.my-explainer@1", target: { kind: "canvas" } }),
    });
  });

  it("detachAttachment() DELETEs the attachment", () => {
    agentsApi.detachAttachment("p1", "att-1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments/att-1", {
      method: "DELETE",
    });
  });

  it("runAttachment() POSTs the message to /run", () => {
    agentsApi.runAttachment("p1", "att-1", "hi");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments/att-1/run", {
      method: "POST",
      body: JSON.stringify({ message: "hi" }),
    });
  });

  it("updateAttachmentIntent() PATCHes the intent (null clears)", () => {
    agentsApi.updateAttachmentIntent("p1", "att-1", "focus on cost");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments/att-1", {
      method: "PATCH",
      body: JSON.stringify({ intent: "focus on cost" }),
    });
    agentsApi.updateAttachmentIntent("p1", "att-1", null);
    expect(mockFetch).toHaveBeenLastCalledWith("/api/agents/projects/p1/attachments/att-1", {
      method: "PATCH",
      body: JSON.stringify({ intent: null }),
    });
  });

  it("updateAttachmentTitle() PATCHes the manual conversation title (memo dev/25)", () => {
    agentsApi.updateAttachmentTitle("p1", "att-1", "Dataset Import Help");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments/att-1", {
      method: "PATCH",
      body: JSON.stringify({ title: "Dataset Import Help" }),
    });
  });

  it("getSession() GETs the attachment's transcript", () => {
    agentsApi.getSession("p1", "att-1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments/att-1/session");
  });

  it("clearSession() DELETEs the transcript", () => {
    agentsApi.clearSession("p1", "att-1");
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/projects/p1/attachments/att-1/session", {
      method: "DELETE",
    });
  });

  it("applyProposal() POSTs the apply action; dismissProposal() DELETEs (memo dev/41)", () => {
    agentsApi.applyProposal("p1", "att-1", "prop-1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att-1/proposals/prop-1/apply",
      { method: "POST" },
    );
    agentsApi.dismissProposal("p1", "att-1", "prop-1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att-1/proposals/prop-1",
      { method: "DELETE" },
    );
  });

  describe("runAttachmentStream()", () => {
    const realFetch = global.fetch;
    afterEach(() => {
      global.fetch = realFetch;
    });

    function streamResponse(frames: string[], ok = true, status = 200, body: unknown = {}) {
      const encoder = new TextEncoder();
      const chunks = frames.map((f) => encoder.encode(f));
      let i = 0;
      return {
        ok,
        status,
        json: () => Promise.resolve(body),
        body: {
          getReader: () => ({
            read: () =>
              Promise.resolve(
                i < chunks.length ? { done: false, value: chunks[i++] } : { done: true, value: undefined },
              ),
          }),
        },
      } as unknown as Response;
    }

    it("parses delta/done frames and resolves the full reply", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: delta\ndata: {"text": "he"}\n\n',
          'event: delta\ndata: {"text": "llo"}\n\nevent: done\ndata: {"reply": "hello"}\n\n',
        ]),
      );
      const deltas: string[] = [];
      const result = await agentsApi.runAttachmentStream("p1", "att-1", "hi", (t) => deltas.push(t));
      expect(deltas).toEqual(["he", "llo"]);
      expect(result.reply).toBe("hello");
      // An old server's plain done frame leaves the dev/37 fields absent.
      expect(result.executionId).toBeUndefined();
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/agents/projects/p1/attachments/att-1/run/stream"),
        expect.objectContaining({ method: "POST", body: JSON.stringify({ message: "hi" }) }),
      );
    });

    it("parses the execution event and the enriched done payload (memo dev/37)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: execution\ndata: {"executionId": "e1"}\n\n',
          'event: delta\ndata: {"text": "hello"}\n\n',
          'event: done\ndata: {"reply": "hello", "executionId": "e1", "usage": {"inputTokens": 7, "outputTokens": 9}}\n\n',
        ]),
      );
      const result = await agentsApi.runAttachmentStream("p1", "att-1", "hi", () => undefined);
      expect(result).toEqual({
        reply: "hello",
        executionId: "e1",
        usage: { inputTokens: 7, outputTokens: 9 },
      });
    });

    it("parses the content event and the done content field (memo dev/39)", async () => {
      const parts = [
        { type: "suggestedPrompts", primary: "Next", alternatives: ["Alt"] },
      ];
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: execution\ndata: {"executionId": "e1"}\n\n',
          'event: delta\ndata: {"text": "hi"}\n\n',
          `event: content\ndata: ${JSON.stringify({ parts })}\n\n`,
          `event: done\ndata: ${JSON.stringify({ reply: "hi", executionId: "e1", usage: null, content: parts })}\n\n`,
        ]),
      );
      const result = await agentsApi.runAttachmentStream("p1", "att-1", "hi", () => undefined);
      expect(result.content).toEqual(parts);
      expect(result.reply).toBe("hi");
    });

    it("takes content from the content event when done omits it (old-server shape)", async () => {
      const parts = [{ type: "card", kind: "result", title: "T", lines: [] }];
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          `event: content\ndata: ${JSON.stringify({ parts })}\n\nevent: done\ndata: {"reply": "hi"}\n\n`,
        ]),
      );
      const result = await agentsApi.runAttachmentStream("p1", "att-1", "hi", () => undefined);
      expect(result.content).toEqual(parts);
    });

    it("routes tool/review events to onEvent (memo dev/41)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: tool_requested\ndata: {"tool": "node.read"}\n\n',
          'event: tool_started\ndata: {"tool": "node.read"}\n\n',
          'event: tool_result\ndata: {"tool": "node.read", "status": "ok"}\n\n',
          'event: review_required\ndata: {"proposalId": "p1", "tool": "node.content.write", "summary": "s"}\n\n',
          'event: delta\ndata: {"text": "hi"}\n\nevent: done\ndata: {"reply": "hi"}\n\n',
        ]),
      );
      const seen: Array<[string, unknown]> = [];
      const result = await agentsApi.runAttachmentStream(
        "p1", "att-1", "hi", () => undefined, (name, payload) => seen.push([name, payload]),
      );
      expect(seen.map(([n]) => n)).toEqual([
        "tool_requested", "tool_started", "tool_result", "review_required",
      ]);
      expect(seen[2][1]).toEqual({ tool: "node.read", status: "ok" });
      expect(result.reply).toBe("hi");
    });

    it("routes a landed change's event to onEvent with its canvas mutation", async () => {
      const canvas = { kind: "node-content-applied", nodeId: "n1", content: "x = 1", agent: "Node Builder" };
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: tool_result\ndata: {"tool": "node.content.write", "status": "applied"}\n\n',
          `event: change\ndata: ${JSON.stringify({ changeId: "c1", attachmentId: "att-1", tool: "node.content.write", canvas })}\n\n`,
          'event: delta\ndata: {"text": "done"}\n\nevent: done\ndata: {"reply": "done"}\n\n',
        ]),
      );
      const seen: Array<[string, unknown]> = [];
      await agentsApi.runAttachmentStream(
        "p1", "att-1", "hi", () => undefined, (name, payload) => seen.push([name, payload]),
      );
      expect(seen.map(([n]) => n)).toEqual(["tool_result", "change"]);
      expect(seen[1][1]).toEqual({ changeId: "c1", attachmentId: "att-1", tool: "node.content.write", canvas });
    });

    it("routes the picture a turn asks of the asker's tab to onEvent", async () => {
      const asked = { requestId: "r1", nodeId: "chart", view: null, askedBy: { account: "9", name: "Ana" } };
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: tool_requested\ndata: {"tool": "view.picture"}\n\n',
          `event: picture_asked\ndata: ${JSON.stringify(asked)}\n\n`,
          'event: delta\ndata: {"text": "seen"}\n\nevent: done\ndata: {"reply": "seen"}\n\n',
        ]),
      );
      const seen: Array<[string, unknown]> = [];
      await agentsApi.runAttachmentStream(
        "p1", "att-1", "hi", () => undefined, (name, payload) => seen.push([name, payload]),
      );
      expect(seen.map(([n]) => n)).toEqual(["tool_requested", "picture_asked"]);
      expect(seen[1][1]).toEqual(asked);
    });

    it("routes a builders' check's run to onEvent, and a stopped turn's note to its result", async () => {
      const check = {
        capability: "content.quality.evaluate", name: "Evaluator", shipped: true, nodeId: "grid", nodeTitle: "Grid",
      };
      const note =
        "Stopped while Grid ran for the check. Nothing the run makes is kept, and Grid's code stays as the builder wrote it.";
      const stopped = { by: { kind: "person", account: "3", name: "Ana" } };
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          `event: check_run_started\ndata: ${JSON.stringify({ ...check, startedAt: 1700000000 })}\n\n`,
          `event: check_run_ended\ndata: ${JSON.stringify({ ...check, outcome: "stopped", durationMs: 48000 })}\n\n`,
          `event: done\ndata: ${JSON.stringify({ reply: "", stopped, stoppedNote: note })}\n\n`,
        ]),
      );
      const seen: Array<[string, unknown]> = [];
      const result = await agentsApi.runAttachmentStream(
        "p1", "att-1", "Check the code you wrote for Grid", () => undefined, (name, payload) => seen.push([name, payload]),
      );
      expect(seen).toEqual([
        ["check_run_started", { ...check, startedAt: 1700000000 }],
        ["check_run_ended", { ...check, outcome: "stopped", durationMs: 48000 }],
      ]);
      expect(result.stopped).toEqual(stopped);
      expect(result.stoppedNote).toBe(note);
    });

    it("skips unknown event names (forward tolerance)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: card\ndata: {"kind": "preview"}\n\n', // a T2 event this client predates
          'event: delta\ndata: {"text": "hello"}\n\nevent: done\ndata: {"reply": "hello"}\n\n',
        ]),
      );
      const deltas: string[] = [];
      const result = await agentsApi.runAttachmentStream("p1", "att-1", "hi", (t) => deltas.push(t));
      expect(deltas).toEqual(["hello"]);
      expect(result.reply).toBe("hello");
    });

    it("throws with status/body on a pre-stream HTTP error (quota 429)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([], false, 429, { error: "daily agent-run limit reached (2/day)", quota: true }),
      );
      await expect(
        agentsApi.runAttachmentStream("p1", "att-1", "hi", () => undefined),
      ).rejects.toMatchObject({ status: 429, message: expect.stringContaining("limit") });
    });

    it("throws on a mid-stream error event", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse(['event: delta\ndata: {"text": "par"}\n\nevent: error\ndata: {"error": "boom"}\n\n']),
      );
      await expect(
        agentsApi.runAttachmentStream("p1", "att-1", "hi", () => undefined),
      ).rejects.toThrow("boom");
    });
  });

  describe("solveAttachmentStream() (dev/63)", () => {
    const realFetch = global.fetch;
    afterEach(() => {
      global.fetch = realFetch;
    });

    function streamResponse(frames: string[]) {
      const encoder = new TextEncoder();
      const chunks = frames.map((f) => encoder.encode(f));
      let i = 0;
      return {
        ok: true,
        status: 200,
        json: () => Promise.resolve({}),
        body: {
          getReader: () => ({
            read: () =>
              Promise.resolve(
                i < chunks.length ? { done: false, value: chunks[i++] } : { done: true, value: undefined },
              ),
          }),
        },
      } as unknown as Response;
    }

    it("dispatches per-node lifecycle events and resolves with the done payload", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: solve_started\ndata: {"executionId": "e1", "targets": ["n1"]}\n\n',
          'event: node_started\ndata: {"nodeId": "n1"}\n\n',
          'event: node_result\ndata: {"nodeId": "n1", "status": "solved", "content": "code"}\n\n',
          'event: done\ndata: {"attachmentId": "a1", "executionId": "e1", "results": {"n1": {"status": "solved"}}, "appliedContents": [], "builderSession": {"phase": "ready"}, "cancelled": false, "notAttempted": []}\n\n',
        ]),
      );
      const seen: Array<[string, unknown]> = [];
      const result = await agentsApi.solveAttachmentStream("p1", "att-1", (n, p) => seen.push([n, p]));
      expect(seen.map(([n]) => n)).toEqual(["solve_started", "node_started", "node_result"]);
      expect(seen[2][1]).toEqual({ nodeId: "n1", status: "solved", content: "code" });
      expect(result.cancelled).toBe(false);
      expect(result.builderSession.phase).toBe("ready");
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/agents/projects/p1/attachments/att-1/solve/stream"),
        expect.objectContaining({ method: "POST", body: JSON.stringify({}) }),
      );
    });





    it("runNode streams the chain and resolves with the report (dev/71)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: run_started\ndata: {"nodeId": "n1", "executionId": "e1"}\n\n',
          'event: node_executed\ndata: {"nodeId": "up1", "index": 0, "total": 2}\n\n',
          'event: done\ndata: {"nodeId": "n1", "ok": true, "order": ["up1", "n1"], "nodes": {}}\n\n',
        ]),
      );
      const seen: string[] = [];
      const result = await agentsApi.runNode("p1", "att-1", { ref: "rb" }, (n) => seen.push(n));
      expect(seen).toEqual(["run_started", "node_executed"]);
      expect(result).toMatchObject({ ok: true, order: ["up1", "n1"] });
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/attachments/att-1/run-node"),
        expect.objectContaining({ method: "POST", body: JSON.stringify({ ref: "rb" }) }),
      );
    });

    it("simulate streams driver events and resolves on done (dev/67-9)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: simulate_started\ndata: {"executionId": "e1", "mode": "auto"}\n\n',
          'event: stage\ndata: {"action": "validate", "ref": "a", "label": "Load"}\n\n',
          'event: change\ndata: {"changeId": "c1", "canvas": {"kind": "node-content-applied", "nodeId": "n1", "content": "x"}}\n\n',
          'event: action_result\ndata: {"action": "validate", "ref": "a", "outcome": "pass", "changeId": "c1"}\n\n',
          'event: done\ndata: {"status": "completed", "mode": "auto"}\n\n',
        ]),
      );
      const seen: string[] = [];
      const result = await agentsApi.simulate("p1", "att-1", "auto", (n) => seen.push(n));
      expect(seen).toEqual(["simulate_started", "stage", "change", "action_result"]);
      expect(result).toMatchObject({ status: "completed" });
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/attachments/att-1/simulate"),
        expect.objectContaining({ method: "POST", body: JSON.stringify({ mode: "auto" }) }),
      );
    });

    it("validateNode streams lifecycle events and resolves on done (dev/67-7)", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: validation_started\ndata: {"nodeId": "n1", "executionId": "e1"}\n\n',
          'event: generation_round\ndata: {"round": 1}\n\n',
          'event: node_executed\ndata: {"nodeId": "up1", "index": 0, "total": 2}\n\n',
          'event: round_verdict\ndata: {"round": 1, "verdict": "pass"}\n\n',
          'event: change\ndata: {"changeId": "c1", "canvas": {"kind": "node-content-applied", "nodeId": "n1", "content": "x"}}\n\n',
          'event: done\ndata: {"verdict": "pass", "rounds": 1, "changeId": "c1", "nodeId": "n1"}\n\n',
        ]),
      );
      const seen: string[] = [];
      const result = await agentsApi.validateNode("p1", "att-1", { ref: "ra" }, (n) => seen.push(n));
      expect(seen).toEqual(["validation_started", "generation_round", "node_executed", "round_verdict", "change"]);
      expect(result).toMatchObject({ verdict: "pass", changeId: "c1" });
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/attachments/att-1/validate-node"),
        expect.objectContaining({ method: "POST", body: JSON.stringify({ ref: "ra" }) }),
      );
    });

    it("posts the retry subset and throws on a mid-stream error event", async () => {
      global.fetch = jest.fn().mockResolvedValue(
        streamResponse([
          'event: solve_started\ndata: {"executionId": "e1", "targets": ["n1"]}\n\n',
          'event: error\ndata: {"error": "boom"}\n\n',
        ]),
      );
      await expect(
        agentsApi.solveAttachmentStream("p1", "att-1", () => undefined, ["n1"]),
      ).rejects.toThrow("boom");
      expect(global.fetch).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({ body: JSON.stringify({ nodeIds: ["n1"] }) }),
      );
    });
  });


  it("cancelSimulate() posts the cancel endpoint (dev/67-9)", () => {
    agentsApi.cancelSimulate("p1", "att-1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att-1/simulate/cancel",
      { method: "POST" },
    );
  });

  it("cancelSolve() posts the cancel endpoint (dev/63)", () => {
    agentsApi.cancelSolve("p1", "att-1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att-1/solve/cancel",
      { method: "POST" },
    );
  });

  it("uploadImport() POSTs the manifest + prompt texts (dev/36)", () => {
    agentsApi.uploadImport({ id: "agent.test.x" }, { "prompts/i.txt": "text" });
    expect(mockFetch).toHaveBeenCalledWith("/api/agents/imports/upload", {
      method: "POST",
      body: JSON.stringify({ manifest: { id: "agent.test.x" }, prompts: { "prompts/i.txt": "text" } }),
    });
  });



  it("undoChange() posts the change's undo path", () => {
    agentsApi.undoChange("p1", "att 1", "c/1");
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att%201/changes/c%2F1/undo",
      { method: "POST" },
    );
  });

  it("undoChange() asked to undo anyway says so in its body: a plan people typed into goes all the same", () => {
    agentsApi.undoChange("p1", "att 1", "c/1", true);
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att%201/changes/c%2F1/undo",
      { method: "POST", body: JSON.stringify({ anyway: true }) },
    );
  });

  it("undoChange() of one fix of a network of lines names it by its number in its body", () => {
    agentsApi.undoChange("p1", "att 1", "c/1", false, 4);
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att%201/changes/c%2F1/undo",
      { method: "POST", body: JSON.stringify({ fix: 4 }) },
    );
  });

  it("answerPicture() posts the PNG a tab drew as image/png to the turn's picture route", () => {
    const png = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });
    agentsApi.answerPicture("p1", "att 1", "k/1", "r 1", png);
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att%201/turns/k%2F1/pictures/r%201",
      { method: "POST", body: png, headers: { "Content-Type": "image/png" } },
    );
  });

  it("answerPicture() posts why a tab drew no picture as JSON", () => {
    agentsApi.answerPicture("p1", "att-1", "k1", "r1", { declined: "not-drawn" });
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/agents/projects/p1/attachments/att-1/turns/k1/pictures/r1",
      { method: "POST", body: JSON.stringify({ declined: "not-drawn" }) },
    );
  });

  describe("readPicture()", () => {
    const realFetch = global.fetch;
    afterEach(() => {
      global.fetch = realFetch;
    });

    it("reads the picture's bytes on the attachment's picture route", async () => {
      const png = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });
      global.fetch = jest.fn().mockResolvedValue({ ok: true, status: 200, blob: () => Promise.resolve(png) });
      await expect(agentsApi.readPicture("p1", "att 1", "pic/1")).resolves.toBe(png);
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringMatching(/\/api\/agents\/projects\/p1\/attachments\/att%201\/pictures\/pic%2F1$/),
        expect.objectContaining({ headers: expect.any(Object) }),
      );
    });

    it("fails with the response's status: 404 once the picture is no longer kept, 403 for anyone but the asker", async () => {
      for (const status of [404, 403]) {
        global.fetch = jest.fn().mockResolvedValue({
          ok: false, status, json: () => Promise.resolve({ error: "refused" }),
        });
        await expect(agentsApi.readPicture("p1", "att-1", "pic-1")).rejects.toMatchObject({ status, message: "refused" });
      }
    });
  });
});
describe("dev/115 — per-node Solve and background-job re-attach streams", () => {
  const realFetch = global.fetch;
  afterEach(() => {
    global.fetch = realFetch;
  });

  function streamResponse(frames: string[]) {
    const encoder = new TextEncoder();
    const chunks = frames.map((f) => encoder.encode(f));
    let i = 0;
    return {
      ok: true,
      status: 200,
      json: () => Promise.resolve({}),
      body: {
        getReader: () => ({
          read: () =>
            Promise.resolve(
              i < chunks.length ? { done: false, value: chunks[i++] } : { done: true, value: undefined },
            ),
        }),
      },
    } as unknown as Response;
  }

  it("solveNodeStream posts the node id and resolves with the done payload", async () => {
    global.fetch = jest.fn().mockResolvedValue(
      streamResponse([
        'event: solve_node_started\ndata: {"nodeId": "n1", "hasContent": true}\n\n',
        'event: generation_round\ndata: {"round": 1}\n\n',
        'event: round_verdict\ndata: {"round": 1, "verdict": "pass"}\n\n',
        'event: done\ndata: {"nodeId": "n1", "verdict": "pass", "rounds": 1, "unchanged": true, "attempts": []}\n\n',
      ]),
    );
    const seen: string[] = [];
    const done = await agentsApi.solveNodeStream("p1", "att-1", "n1", (n) => seen.push(n));
    expect(seen).toEqual(["solve_node_started", "generation_round", "round_verdict"]);
    expect(done).toMatchObject({ verdict: "pass", unchanged: true });
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/agents/projects/p1/attachments/att-1/solve-node"),
      expect.objectContaining({ method: "POST", body: JSON.stringify({ nodeId: "n1" }) }),
    );
  });

  it("attachJobStream is a GET that replays, tails, and resolves with done (or null)", async () => {
    global.fetch = jest.fn().mockResolvedValue(
      streamResponse([
        'event: job\ndata: {"executionId": "e1", "kind": "solve-batch", "status": "running"}\n\n',
        'event: solve_started\ndata: {"executionId": "e1", "targets": ["n1"]}\n\n',
        'event: node_verdict\ndata: {"nodeId": "n1", "round": 1, "verdict": "pass"}\n\n',
        'event: done\ndata: {"attachmentId": "a1", "executionId": "e1", "results": {"n1": {"status": "solved", "verdict": "pass"}}, "appliedContents": [], "builderSession": {"phase": "ready"}}\n\n',
      ]),
    );
    const seen: string[] = [];
    const done = await agentsApi.attachJobStream("p1", "att-1", (n) => seen.push(n));
    expect(seen).toEqual(["job", "solve_started", "node_verdict"]);
    expect(done).toMatchObject({ executionId: "e1" });
    const init = (global.fetch as jest.Mock).mock.calls[0][1] as RequestInit;
    expect(init.method).toBe("GET");
    expect(init.body).toBeUndefined();
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toContain("/attachments/att-1/jobs/stream");
    // An errored job's replay ends without done → null, no throw.
    global.fetch = jest.fn().mockResolvedValue(
      streamResponse(['event: job\ndata: {"executionId": "e2", "status": "error"}\n\n']),
    );
    expect(await agentsApi.attachJobStream("p1", "att-1", () => undefined)).toBeNull();
  });

  it("attachJobStream says in plain words that the Solve stopped when its error event holds no text", async () => {
    // Step 5.48: the words the page shows, with no "job" in them.
    global.fetch = jest.fn().mockResolvedValue(
      streamResponse([
        'event: job\ndata: {"executionId": "e3", "kind": "solve-batch", "status": "running"}\n\n',
        "event: error\ndata: {}\n\n",
      ]),
    );
    await expect(agentsApi.attachJobStream("p1", "att-1", () => undefined)).rejects.toThrow(
      new Error("the Solve in the background stopped on an error"),
    );
  });
});
