/**
 * A plan's Undo asks first when people typed into the plan's nodes after it
 * landed (step 7.3 of the agent chat plan, boards signed off on 11-28).
 *
 * The server undoes nothing then and names who typed where (`typed`), and
 * the plan's card asks in its Undo's place: "You typed into **Branch
 * points** and **Library branch map** after this plan landed. Undo removes
 * them with what you typed.", with Undo anyway (white) and Keep (dark, the
 * default, in focus). Keep closes the question and changes nothing. Undo
 * anyway asks the server again to undo it all the same, and the card,
 * undone, says "What you typed into Branch points and Library branch map is
 * kept in Provenance, in the version before this Undo.", in the card's body
 * text colour, #45454F, as the Undone board draws it. The viewer is "you";
 * everyone else is named. A plan's card that holds no plan of its own, which
 * draws its lines and its Undo in place of the plan's rows, asks the same.
 *
 * The colour is read from the source: Jest maps CSS modules to
 * `identity-obj-proxy`, so a rendered assertion cannot see which rules apply.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import type { AgentChangePart, AgentPlanTypedNode } from "../../services/agents";
import { declaredValue } from "../_support/cssRules";

const SRC = path.resolve(__dirname, "../..");
const CARD = fs.readFileSync(path.join(SRC, "components/agents/content/AgentReviewCard.module.css"), "utf8");
const TOKENS = fs.readFileSync(path.join(SRC, "styles/curioTokens.css"), "utf8");
const token = (name: string) => new RegExp(`\\n\\s*${name}:\\s*([^;]+);`).exec(TOKENS)?.[1].trim();

const ALICE = { account: "1", name: "Alice" };
const ANA = { account: "2", name: "Ana" };
const BEN = { account: "3", name: "Ben" };

/** The plan of the boards, landed, as its turn's card carries it. */
const plan = (overrides: Partial<AgentChangePart> = {}): AgentChangePart => ({
  type: "change",
  changeId: "c1",
  tool: "dataflow.plan.write",
  kind: "plan",
  planId: "plan-1",
  summary: "Plan · 3 nodes, 2 edges",
  preview: "",
  status: "applied",
  lines: ["+3 nodes · +2 connections"],
  plan: {
    goal: "Map the Chicago Public Library branches",
    nodes: [
      { ref: "cpl", nodeType: "curio.builtin/python-computation", title: "CPL branches", intent: "Load the branches." },
      { ref: "points", nodeType: "curio.builtin/python-computation", title: "Branch points", intent: "Make points." },
      { ref: "map", nodeType: "curio.builtin/python-computation", title: "Library branch map", intent: "Map them." },
    ],
    edgeCount: 2,
    edges: [
      { from: "cpl", to: "points", fromLabel: "CPL branches", toLabel: "Branch points" },
      { from: "points", to: "map", fromLabel: "Branch points", toLabel: "Library branch map" },
    ],
  },
  ...overrides,
});

const typedInto = (...nodes: Array<[string, Array<{ account: string; name?: string | null }>]>): AgentPlanTypedNode[] =>
  nodes.map(([name, by]) => ({ nodeId: `id-${name}`, name, by }));

/** The server's answer to an Undo that asks first: nothing undone. */
const asks = (typed: AgentPlanTypedNode[]) => ({ attachmentId: "a1", changeId: "c1", status: "applied", canvas: [], typed });

const STATE = { appliedRefs: ["cpl", "points", "map"] };

const question = () => screen.getByRole("group", { name: "Undo this plan?" });

describe("a plan's Undo asks first when people typed into its nodes", () => {
  it("asks in its Undo's place, naming the nodes you typed into in bold, with Undo anyway and Keep, Keep in focus", async () => {
    const typed = typedInto(["Branch points", [ALICE]], ["Library branch map", [ALICE]]);
    const onUndo = jest.fn().mockResolvedValue(asks(typed));
    render(<AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />);

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));

    await waitFor(() => expect(question()).toBeInTheDocument());
    expect(onUndo).toHaveBeenCalledWith("c1");
    expect(question()).toHaveTextContent(
      "You typed into Branch points and Library branch map after this plan landed. Undo removes them with what you typed.",
    );
    const bold = Array.from(question().querySelectorAll("b")).map((name) => name.textContent);
    expect(bold).toEqual(["Branch points", "Library branch map"]);
    // The question stands in the Undo's place: no Undo is offered beside it.
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    const anyway = within(question()).getByRole("button", { name: "Undo anyway" });
    const keep = within(question()).getByRole("button", { name: "Keep" });
    expect(anyway).toHaveAttribute("data-tooltip", "Removes the plan's nodes, with what was typed into them");
    expect(keep).toHaveAttribute("data-tooltip", "Leaves the plan and its nodes as they are");
    expect(keep).toHaveFocus();
    // Undo anyway first, then Keep, the default, as the boards draw them.
    expect(within(question()).getAllByRole("button").map((button) => button.textContent)).toEqual([
      "Undo anyway",
      "Keep",
    ]);
  });

  it("Keep closes the question and changes nothing: the card reads as before, with its Undo", async () => {
    const onUndo = jest.fn().mockResolvedValue(asks(typedInto(["Branch points", [ALICE]])));
    render(<AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(question()).toBeInTheDocument());

    fireEvent.click(within(question()).getByRole("button", { name: "Keep" }));

    expect(screen.queryByRole("group", { name: "Undo this plan?" })).toBeNull();
    const undo = screen.getByRole("button", { name: "Undo" });
    expect(undo).toBeEnabled();
    expect(undo).toHaveFocus();
    expect(onUndo).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Undone")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("Undo anyway asks the server again to undo it all the same, and neither button acts while it works", async () => {
    let answered: (value: unknown) => void = () => undefined;
    const typed = typedInto(["Branch points", [ALICE]], ["Library branch map", [ALICE]]);
    const onUndo = jest
      .fn()
      .mockResolvedValueOnce(asks(typed))
      .mockImplementationOnce(() => new Promise((resolve) => (answered = resolve)));
    const { rerender } = render(
      <AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(question()).toBeInTheDocument());

    fireEvent.click(within(question()).getByRole("button", { name: "Undo anyway" }));

    expect(onUndo).toHaveBeenLastCalledWith("c1", true);
    expect(within(question()).getByRole("button", { name: "Undoing…" })).toBeDisabled();
    expect(within(question()).getByRole("button", { name: "Keep" })).toBeDisabled();
    // The chat, read after the Undo, holds the card undone, with who typed where.
    rerender(
      <AgentChangeCard
        part={plan({ status: "undone", typed })}
        planNodeState={STATE}
        onUndo={onUndo}
        viewerAccount={ALICE.account}
      />,
    );
    await act(async () => {
      answered({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [], typed });
    });
    expect(screen.queryByRole("group", { name: "Undo this plan?" })).toBeNull();
    expect(screen.getByText("Undone")).toBeInTheDocument();
    expect(
      screen.getByText(
        "What you typed into Branch points and Library branch map is kept in Provenance, in the version before this Undo.",
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Details"]);
  });

  it("a refused Undo anyway says why, and the card offers its Undo again", async () => {
    const why = "Ana changed this dataflow after; nothing was undone.";
    const onUndo = jest
      .fn()
      .mockResolvedValueOnce(asks(typedInto(["Branch points", [ALICE]])))
      .mockRejectedValueOnce(new Error(why));
    render(<AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(question()).toBeInTheDocument());

    fireEvent.click(within(question()).getByRole("button", { name: "Undo anyway" }));

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(why));
    expect(screen.queryByRole("group", { name: "Undo this plan?" })).toBeNull();
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
  });

  it("an Undo the server took asks nothing", async () => {
    const onUndo = jest.fn().mockResolvedValue({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [] });
    render(<AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />);

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled());
    expect(screen.queryByRole("group", { name: "Undo this plan?" })).toBeNull();
    expect(onUndo).toHaveBeenCalledTimes(1);
  });

  it("a card another tab undid while it asked asks no more", async () => {
    const onUndo = jest.fn().mockResolvedValue(asks(typedInto(["Branch points", [ANA]])));
    const { rerender } = render(
      <AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(question()).toBeInTheDocument());

    rerender(
      <AgentChangeCard part={plan({ status: "undone" })} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />,
    );

    expect(screen.queryByRole("group", { name: "Undo this plan?" })).toBeNull();
    expect(screen.getByText("Undone")).toBeInTheDocument();
  });

  it("a plan's card that holds no plan of its own asks in its Undo's place too, and says what was kept once undone", async () => {
    const typed = typedInto(["Count", [ANA]]);
    const onUndo = jest
      .fn()
      .mockResolvedValueOnce(asks(typed))
      .mockResolvedValueOnce({ attachmentId: "a1", changeId: "c1", status: "undone", canvas: [], typed });
    const { rerender } = render(
      <AgentChangeCard part={plan({ plan: undefined })} onUndo={onUndo} viewerAccount={ALICE.account} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));

    await waitFor(() =>
      expect(question()).toHaveTextContent(
        "Ana typed into Count after this plan landed. Undo removes it with what Ana typed.",
      ),
    );
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    expect(within(question()).getByRole("button", { name: "Keep" })).toHaveFocus();
    fireEvent.click(within(question()).getByRole("button", { name: "Undo anyway" }));
    expect(onUndo).toHaveBeenLastCalledWith("c1", true);
    rerender(
      <AgentChangeCard part={plan({ plan: undefined, status: "undone", typed })} onUndo={onUndo} viewerAccount={ALICE.account} />,
    );

    await waitFor(() => expect(screen.queryByRole("group", { name: "Undo this plan?" })).toBeNull());
    expect(screen.getByText("Undone")).toBeInTheDocument();
    expect(
      screen.getByText("What Ana typed into Count is kept in Provenance, in the version before this Undo."),
    ).toBeInTheDocument();
  });
});

describe("the Undone line, as the Undone board draws it", () => {
  it("is in the card's body text colour, #45454F", () => {
    expect(declaredValue(CARD, ".planUndoKept", "color")).toBe("var(--curio-text-body)");
    expect(token("--curio-text-body")).toBe("#45454F");
  });
});

describe("the question and the Undone line name who typed, the viewer as you, and the nodes whole", () => {
  it.each([
    [
      "someone else, into one node",
      typedInto(["Library branch map", [ANA]]),
      "Ana typed into Library branch map after this plan landed. Undo removes it with what Ana typed.",
      "What Ana typed into Library branch map is kept in Provenance, in the version before this Undo.",
    ],
    [
      "you and someone else",
      typedInto(["Branch points", [ANA, ALICE]], ["Library branch map", [ANA]]),
      "You and Ana typed into Branch points and Library branch map after this plan landed. Undo removes them with what you and Ana typed.",
      "What you and Ana typed into Branch points and Library branch map is kept in Provenance, in the version before this Undo.",
    ],
    [
      "three people into three nodes",
      typedInto(["CPL branches", [BEN]], ["Branch points", [ANA]], ["Library branch map", [ALICE]]),
      "You, Ben and Ana typed into CPL branches, Branch points and Library branch map after this plan landed. Undo removes them with what you, Ben and Ana typed.",
      "What you, Ben and Ana typed into CPL branches, Branch points and Library branch map is kept in Provenance, in the version before this Undo.",
    ],
    [
      "someone the history names by no name",
      typedInto(["Branch points", [{ account: "9", name: null }]]),
      "Someone typed into Branch points after this plan landed. Undo removes it with what Someone typed.",
      "What Someone typed into Branch points is kept in Provenance, in the version before this Undo.",
    ],
  ])("%s", async (_who, typed, asked, kept) => {
    const onUndo = jest.fn().mockResolvedValue(asks(typed));
    const { unmount } = render(
      <AgentChangeCard part={plan()} planNodeState={STATE} onUndo={onUndo} viewerAccount={ALICE.account} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(question()).toHaveTextContent(asked));
    unmount();
    render(<AgentChangeCard part={plan({ status: "undone", typed })} planNodeState={STATE} viewerAccount={ALICE.account} />);
    expect(screen.getByText(kept)).toBeInTheDocument();
  });

  it("names the viewer you in every tab: Ana reads her own typing as hers, and Alice's by Alice's name", () => {
    const typed = typedInto(["Branch points", [ALICE]], ["Library branch map", [ANA]]);
    const { unmount } = render(
      <AgentChangeCard part={plan({ status: "undone", typed })} planNodeState={STATE} viewerAccount={ANA.account} />,
    );
    expect(
      screen.getByText(
        "What you and Alice typed into Branch points and Library branch map is kept in Provenance, in the version before this Undo.",
      ),
    ).toBeInTheDocument();
    unmount();
    render(<AgentChangeCard part={plan({ status: "undone", typed })} planNodeState={STATE} viewerAccount={BEN.account} />);
    expect(
      screen.getByText(
        "What Alice and Ana typed into Branch points and Library branch map is kept in Provenance, in the version before this Undo.",
      ),
    ).toBeInTheDocument();
  });

  it("a plan undone with nothing typed keeps no such line", () => {
    render(<AgentChangeCard part={plan({ status: "undone" })} planNodeState={STATE} viewerAccount={ALICE.account} />);
    expect(screen.getByText("Undone")).toBeInTheDocument();
    expect(screen.queryByText(/is kept in Provenance/)).toBeNull();
  });
});
