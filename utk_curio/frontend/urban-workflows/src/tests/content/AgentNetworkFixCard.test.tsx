/**
 * The cards of `network.fix`, drawn from the cases the server's tests hold
 * its half to (`networkChanges.cases.json`), in the looks of boards 3 and 4a.
 *
 * The fixes one call made in a network of lines: how many, in the node as its
 * header names it now, and how many edits they are in its list; a row for
 * each, with its own Undo, which asks for the fix by its number; what the
 * agent left as it is, with why; and the Undo of all that are left, while
 * there are two or more. Why a fix was not undone is under its row.
 *
 * The Save output of the node that holds them, turned on: whose Data Catalog
 * keeps the network, by what name and when, what to do with it next, and its
 * Undo.
 *
 * The titles of the fixes are the server's words and what was left is the
 * agent's: neither is read as markup. A card's `lines` are for the agents.
 * A call that failed has no card, and the line under the reply says why.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: { runAttachmentStream: jest.fn(), getSession: jest.fn() },
}));
// The turn's cards reach the flow provider's module graph (vega and the
// rest); the chat panel's own suite keeps it out the same way.
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ playAllNodes: jest.fn(), projectDirty: false }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { catalog: jest.fn(), listInstalled: jest.fn(), resolve: jest.fn() },
}));

import { MemoryRouter } from "react-router-dom";

import { AgentTurn, type AgentTurnActions } from "../../components/agents/attach/chat/AgentTurn";
import { AgentChangeCard } from "../../components/agents/content/AgentChangeCard";
import type {
  AgentAttachment,
  AgentChangePart,
  AgentNetworkFixes,
  AgentNetworkSave,
  AgentSessionTurn,
} from "../../services/agents";
import { declaredValue } from "../_support/cssRules";
import {
  NODE,
  SAVED,
  SAVED_BY_AN_EDITOR,
  SAVE_UNDONE,
  SEVEN_FIXES,
  UNDO_ALL,
  UNDO_ALL_BUT_ONE,
  UNDO_ONE,
  UNDO_REFUSED,
  answerTo,
  cardAfter,
  cardWithout,
  type FixesCard,
} from "../_support/networkChanges";

type CardProps = React.ComponentProps<typeof AgentChangeCard>;

/** *part*'s card as a chat draws it while its node is on the canvas. */
const card = (part: AgentChangePart, props: Partial<CardProps> = {}) => (
  <AgentChangeCard part={part} nodeName={NODE.name} onUndo={jest.fn()} {...props} />
);

/** A card of the fixes in *network*, else as the seven's. */
const fixesCard = (network: Partial<AgentNetworkFixes>, overrides: Partial<FixesCard> = {}): FixesCard => ({
  ...SEVEN_FIXES,
  ...overrides,
  network: { ...SEVEN_FIXES.network, ...network },
});

const title = () => screen.getByRole("group", { name: /^Change: / }).querySelector(".header")?.textContent;
const rows = () => within(screen.getByRole("list")).getAllByRole("listitem");
const titleOfFix = (n: number) => SEVEN_FIXES.network.fixes.find((fix) => fix.n === n)!.title;
/** The row of the seven's fix *n*, and its Undo. */
const rowOf = (n: number) => screen.getByText(titleOfFix(n)).closest("li")!;
const undoOf = (n: number) => within(rowOf(n)).getByRole("button", { name: `Undo: ${titleOfFix(n)}` });
const undoAll = () => screen.queryByRole("button", { name: /^Undo all/ });

/** Why fix 2 stays while fix 5 builds on it, and once a person's edit does. */
const BUILDS_ON = UNDO_REFUSED.refused!.message;
const [KEPT] = UNDO_ALL_BUT_ONE.kept!;

async function clicks(button: HTMLElement) {
  await act(async () => {
    fireEvent.click(button);
  });
}

describe("the card of the fixes in a network of lines", () => {
  it("says how many the call made, in the node by the name its header shows, how many edits they are, and what was left", () => {
    render(card(SEVEN_FIXES));

    expect(screen.getByRole("group", { name: "Change: 7 fixes in Sidewalk network, fixed" })).toBeInTheDocument();
    expect(title()).toBe("7 fixes in Sidewalk network, fixed");
    expect(screen.getByText("11 edits in its list, each labelled Network Fixer.")).toBeInTheDocument();
    expect(
      screen.getByText("Left as they are: d1 ends at a wall, and b1 and c1 cross on a bridge."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo all 7" })).toBeEnabled();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("follows the node's name, and says the change's own summary once the node is off the canvas", () => {
    const part = fixesCard({}, { summary: "7 fixes in Pedestrian network" });
    const { rerender } = render(card(part, { nodeName: "West Loop sidewalks" }));
    expect(title()).toBe("7 fixes in West Loop sidewalks");

    rerender(card(part, { nodeName: null }));
    expect(title()).toBe("7 fixes in Pedestrian network");
  });

  it("has a row for each fix, in the call's order, by the server's title, with an Undo that says which fix it is", () => {
    render(card(SEVEN_FIXES));

    expect(rows().map((row) => row.querySelector(".networkFixTitle")?.textContent)).toEqual([
      "Snapped the end of b1 onto a1",
      "Split c1 and a1 where they cross",
      "a1: a corner where 1 line ends on it",
      "Joined f1 to a1, 9 m away",
      "Removed e1, drawn twice with a1",
      "Removed g1, cut off from the rest (40 m)",
      "Removed the dead end h1 (12 m)",
    ]);
    for (const row of rows()) {
      const undo = within(row).getByRole("button", { name: `Undo: ${row.querySelector(".networkFixTitle")!.textContent}` });
      expect(undo).toHaveTextContent(/^Undo$/);
    }
    expect(screen.queryByText("Undone")).toBeNull();
  });

  it("asks for a row's fix by its number, not by the row's place: the third row is fix 4", async () => {
    const onUndo = jest.fn().mockResolvedValue(answerTo(UNDO_ONE));
    render(card(SEVEN_FIXES, { onUndo }));

    const third = rows()[2];
    expect(third).toHaveTextContent("a1: a corner where 1 line ends on it");
    await clicks(within(third).getByRole("button"));
    expect(onUndo.mock.calls).toEqual([["change-1", false, 4]]);
  });

  it("asks for the change itself with Undo all", async () => {
    const onUndo = jest.fn().mockResolvedValue(answerTo(UNDO_ALL));
    render(card(SEVEN_FIXES, { onUndo }));

    await clicks(undoAll()!);
    expect(onUndo.mock.calls).toEqual([["change-1"]]);
  });

  it("once a fix is undone says so in its Undo's place, and counts the edits and the fixes left, the title the call's own", () => {
    render(card(cardAfter(UNDO_ONE)));

    expect(title()).toBe("7 fixes in Sidewalk network, fixed");
    expect(screen.getByText("10 edits in its list, each labelled Network Fixer.")).toBeInTheDocument();
    expect(rows()).toHaveLength(7);
    expect(within(rowOf(5)).getByText("Undone")).toBeInTheDocument();
    expect(within(rowOf(5)).queryByRole("button")).toBeNull();
    expect(screen.getAllByText("Undone")).toHaveLength(1);
    for (const n of [1, 2, 4, 6, 7, 8]) expect(undoOf(n)).toBeEnabled();
    expect(undoAll()).toHaveTextContent("Undo all 6");
  });

  it("has no Undo all with one fix left, whose own row is enough", () => {
    render(card(cardWithout(SEVEN_FIXES, [1, 2, 4, 5, 6, 7], 1)));

    expect(screen.getByText("1 edit in its list, labelled Network Fixer.")).toBeInTheDocument();
    expect(undoOf(8)).toBeEnabled();
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });

  it("of one fix says so in the singular, and says nothing was left when nothing was", () => {
    render(card(fixesCard({ edits: 1, fixes: SEVEN_FIXES.network.fixes.slice(-1), left: [] })));

    expect(title()).toBe("1 fix in Sidewalk network, fixed");
    expect(rows()).toHaveLength(1);
    expect(undoOf(8)).toBeEnabled();
    expect(undoAll()).toBeNull();
    expect(screen.queryByText(/Left as/)).toBeNull();
  });

  it("ends as every change's card does once all are undone, with no line about edits", () => {
    const { container } = render(card(cardAfter(UNDO_ALL)));

    expect(title()).toBe("7 fixes in Sidewalk network, fixed");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/in its list/)).toBeNull();
    expect(rows().map((row) => within(row).getByText("Undone"))).toHaveLength(7);
    expect(container.querySelector(".changeFoot .outcome")).toHaveTextContent(/^Undone$/);
  });

  it.each([
    [[{ lines: ["d1"], why: "ends at a wall" }], "Left as they are: d1 ends at a wall."],
    [
      [
        { lines: ["d1"], why: "ends at a wall" },
        { lines: ["1388", "1389", "1390"], why: "are stairs in a yard" },
        { lines: ["b1", "c1"], why: "cross on a bridge" },
      ],
      "Left as they are: d1 ends at a wall, 1388, 1389 and 1390 are stairs in a yard, and b1 and c1 cross on a bridge.",
    ],
  ])("says every line the agent left, with why", (left, words) => {
    render(card(fixesCard({ left })));
    expect(screen.getByText(words)).toBeInTheDocument();
  });

  it("offers no Undo in a chat the viewer only reads", () => {
    render(card(cardAfter(UNDO_ONE), { onUndo: undefined }));

    expect(rows()).toHaveLength(7);
    expect(screen.getAllByText("Undone")).toHaveLength(1);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("while one Undo runs says so in its place and lets no other start, and drops what the fix was told before", async () => {
    let answered: (value: unknown) => void = () => undefined;
    const onUndo = jest
      .fn()
      .mockRejectedValueOnce(new Error(BUILDS_ON))
      .mockImplementationOnce(() => new Promise((resolve) => (answered = resolve)));
    render(card(SEVEN_FIXES, { onUndo }));
    await clicks(undoOf(2));
    expect(within(rowOf(2)).getByRole("alert")).toHaveTextContent(BUILDS_ON);

    await clicks(undoOf(2));
    const busy = within(rowOf(2)).getByRole("button", { name: `Undoing: ${titleOfFix(2)}` });
    expect(busy).toHaveTextContent(/^Undoing…$/);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getAllByRole("button")).toHaveLength(8);
    for (const button of screen.getAllByRole("button")) expect(button).toBeDisabled();
    fireEvent.click(undoOf(5));
    fireEvent.click(undoAll()!);
    expect(onUndo).toHaveBeenCalledTimes(2);

    await act(async () => answered(answerTo(UNDO_ONE)));
    for (const button of screen.getAllByRole("button")) expect(button).toBeEnabled();
  });

  it("while Undo all runs says so in its place, and drops what each fix was told before", async () => {
    let answered: (value: unknown) => void = () => undefined;
    const onUndo = jest
      .fn()
      .mockRejectedValueOnce(new Error(BUILDS_ON))
      .mockImplementationOnce(() => new Promise((resolve) => (answered = resolve)));
    render(card(SEVEN_FIXES, { onUndo }));
    await clicks(undoOf(2));
    await clicks(undoAll()!);

    expect(screen.getByRole("button", { name: "Undoing…" })).toBeDisabled();
    for (const n of [1, 2, 4, 5, 6, 7, 8]) expect(undoOf(n)).toBeDisabled();
    expect(screen.queryByRole("alert")).toBeNull();

    await act(async () => answered(answerTo(UNDO_ALL)));
    expect(undoAll()).toBeEnabled();
  });
});

describe("why a fix was not undone", () => {
  it("is under the fix's row once its own Undo is refused, and the fix keeps its Undo", async () => {
    render(card(SEVEN_FIXES, { onUndo: jest.fn().mockRejectedValue(new Error(BUILDS_ON)) }));
    await clicks(undoOf(2));

    expect(within(rowOf(2)).getByRole("alert")).toHaveTextContent(BUILDS_ON);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(undoOf(2)).toBeEnabled();
    expect(undoAll()).toHaveTextContent("Undo all 7");
  });

  it("is under the row of the fix an Undo of all left, the others undone", async () => {
    const onUndo = jest.fn().mockResolvedValue(answerTo(UNDO_ALL_BUT_ONE));
    const { rerender } = render(card(SEVEN_FIXES, { onUndo }));
    await clicks(undoAll()!);
    // The chat is read again after the Undo, and hands the card as it left it.
    rerender(card(cardAfter(UNDO_ALL_BUT_ONE), { onUndo }));

    expect(KEPT.n).toBe(2);
    expect(within(rowOf(2)).getByRole("alert")).toHaveTextContent(KEPT.message);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(undoOf(2)).toBeEnabled();
    expect(screen.getAllByText("Undone")).toHaveLength(6);
    expect(undoAll()).toBeNull();
    expect(screen.getByText("4 edits in its list, each labelled Network Fixer.")).toBeInTheDocument();

    // Undone since, by whoever undid it, the fix has nothing more to say.
    rerender(card(cardAfter(UNDO_ALL), { onUndo }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is what the chat keeps, by the fix's number, on a card drawn anew", () => {
    const refusalOfFix = jest.fn((n: number) => (n === 2 ? KEPT.message : null));
    const { rerender } = render(card(cardAfter(UNDO_ALL_BUT_ONE), { refusalOfFix }));
    expect(within(rowOf(2)).getByRole("alert")).toHaveTextContent(KEPT.message);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(refusalOfFix).not.toHaveBeenCalledWith(3);

    rerender(card(cardAfter(UNDO_ALL), { refusalOfFix }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is on the card itself, in no row, when the whole Undo is refused", async () => {
    const why = "The dataflow could not be written. Nothing was undone.";
    const { unmount } = render(card(SEVEN_FIXES, { onUndo: jest.fn().mockRejectedValue(new Error(why)) }));
    await clicks(undoAll()!);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent(why);
    expect(screen.getByRole("alert").closest("li")).toBeNull();
    unmount();

    // As the chat keeps it, on a card drawn anew.
    render(card(SEVEN_FIXES, { refusal: why }));
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent(why);
    expect(screen.getByRole("alert").closest("li")).toBeNull();
  });
});

const save = (part: AgentChangePart) => (part.network as AgentNetworkSave).save;
/** A save's card, *overrides* set on what it holds. */
const saved = (overrides: Partial<AgentNetworkSave["save"]>): AgentChangePart => ({
  ...SAVED,
  network: { save: { ...save(SAVED), ...overrides } },
});
/** Each row of a save's card, its name and its words. */
const saveRows = () =>
  screen.getAllByRole("term").map((name) => [name.textContent, name.nextElementSibling?.textContent]);
/** What a save's card says to do next. */
const next = () => {
  const list = screen.getByRole("list");
  expect(list.previousElementSibling).toHaveTextContent("What you can do next");
  return within(list).getAllByRole("listitem").map((item) => item.textContent);
};

describe("the card of a network's Save output, turned on", () => {
  it("says to the dataflow's owner where the network is kept, by what name and when, and what to do with it", async () => {
    const onUndo = jest.fn().mockResolvedValue(SAVE_UNDONE);
    render(card(SAVED, { onUndo }));

    expect(title()).toBe("Turned on Save output of Sidewalk network, fixed");
    expect(saveRows()).toEqual([
      ["Kept in", "the Data Catalog, under Saved outputs"],
      ["As", "Sidewalk network, fixed: the node's name, so a new name on the node names the next one"],
      ["When", "at each run of the node, from its next one"],
    ]);
    expect(next()).toEqual([
      "Use it in another dataflow. There, Browse Data Catalog + in the Datasets palette finds it by its name; add it, then drag it onto the canvas.",
      "Get a GeoJSON file. Fixed network file, the Data Export node below, writes one at each run; its Download saves it. The Data Catalog's Export gives one too.",
    ]);
    await clicks(screen.getByRole("button", { name: "Undo" }));
    expect(onUndo.mock.calls).toEqual([["change-2"]]);
  });

  it("says that an editor's save is the owner's, from the owner's runs", () => {
    render(card(SAVED_BY_AN_EDITOR));

    expect(title()).toBe("Turned on Save output of Sidewalk network, fixed");
    expect(saveRows()).toEqual([
      ["Kept in", "Ana's Data Catalog, under Saved outputs"],
      ["As", "Sidewalk network, fixed: the node's name, so a new name on the node names the next one"],
      ["When", "at each run of the node by Ana, from the next one"],
    ]);
    expect(next()).toEqual([
      "Use it in another dataflow of Ana's. There, Ana finds it by its name with Browse Data Catalog + in the Datasets palette, adds it, then drags it onto the canvas.",
      "Get a GeoJSON file. Connect a Data Export node below the node: it writes one at each run, and its Download saves it.",
    ]);
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
  });

  it.each([
    [
      "names every Data Export node below",
      ["Fixed network file", "Backup"],
      "Fixed network file and Backup, the Data Export nodes below, each write one at each run; their Download saves it.",
    ],
    [
      "says to connect one when there is none",
      [],
      "Connect a Data Export node below the node: it writes one at each run, and its Download saves it.",
    ],
  ])("%s", (_what, exports, words) => {
    render(card(saved({ exports })));
    expect(next()[1]).toBe(`Get a GeoJSON file. ${words} The Data Catalog's Export gives one too.`);
  });

  it("follows the node's name, and says the name it had once the node is off the canvas", () => {
    const { rerender } = render(card(SAVED, { nodeName: "West Loop sidewalks" }));
    const called = (name: string) => `${name}: the node's name, so a new name on the node names the next one`;
    expect(title()).toBe("Turned on Save output of West Loop sidewalks");
    expect(saveRows()[1]).toEqual(["As", called("West Loop sidewalks")]);

    rerender(card(SAVED, { nodeName: null }));
    expect(title()).toBe("Turned on Save output of Sidewalk network, fixed");
    expect(saveRows()[1]).toEqual(["As", called("Sidewalk network, fixed")]);
  });

  it("once undone says so, and nothing of a network that is no longer kept", () => {
    render(card({ ...SAVED, status: "undone" }));

    expect(title()).toBe("Turned on Save output of Sidewalk network, fixed");
    expect(screen.getByText("Undone")).toBeInTheDocument();
    expect(screen.queryAllByRole("term")).toHaveLength(0);
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says why its Undo was refused, and stands", async () => {
    const why = "Ben changed this node after; nothing was undone.";
    render(card(SAVED, { onUndo: jest.fn().mockRejectedValue(new Error(why)) }));
    await clicks(screen.getByRole("button", { name: "Undo" }));

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(why));
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
    expect(saveRows()).toHaveLength(3);
  });
});

describe("the words of a network's cards", () => {
  /** Text no card may take for markup. */
  const IMAGE = "<img src=x onerror=alert(1)>";

  it("are inert: a line's id, why a line was left and a node's name are text", () => {
    const { container, unmount } = render(
      card(
        fixesCard({
          fixes: [{ n: 1, title: `Removed ${IMAGE}, drawn twice with **a1**`, status: "applied" }],
          left: [{ lines: ["<b>d1</b>"], why: "ends at [a wall](https://example.org)" }],
        }),
      ),
    );
    expect(container.querySelector("img, b, strong, a, script")).toBeNull();
    expect(screen.getByText(`Removed ${IMAGE}, drawn twice with **a1**`)).toBeInTheDocument();
    expect(
      screen.getByText("Left as they are: <b>d1</b> ends at [a wall](https://example.org)."),
    ).toBeInTheDocument();
    unmount();

    render(card(saved({ owner: `<b>Ana</b>`, exports: [IMAGE] }), { nodeName: IMAGE }));
    expect(document.querySelector("img")).toBeNull();
    // Each of the two leads is bold, and nothing a person named is.
    expect(Array.from(document.querySelectorAll("b"), (b) => b.textContent)).toEqual([
      "Use it in another dataflow of <b>Ana</b>'s.",
      "Get a GeoJSON file.",
    ]);
    expect(title()).toBe(`Turned on Save output of ${IMAGE}`);
    expect(next()[1]).toContain(`${IMAGE}, the Data Export node below`);
  });

  it("are never the card's lines, which are for the agents", () => {
    const lines = ["Fix 1: snap b1 to a1, which gave new-11", "Undo of one fix: network.fix"];
    for (const part of [SEVEN_FIXES, cardAfter(UNDO_ALL), SAVED, SAVED_BY_AN_EDITOR]) {
      const { container, unmount } = render(card({ ...part, lines }));
      expect(container.textContent).not.toMatch(/new-11|network\.fix/);
      unmount();
    }
  });
});

describe("a reply whose turn fixed a network", () => {
  const attachment: AgentAttachment = {
    attachmentId: "a1",
    coord: "agent.curio.network-fixer@1",
    target: { kind: "node", targetId: "map-1" },
    sessionId: "s1",
    revision: 1,
    name: "Network Fixer",
    category: "view",
    hooks: [],
    intent: null,
    intentEdited: false,
    title: null,
    titleEdited: false,
  };

  function renderTurn(turn: AgentSessionTurn, more: Partial<AgentTurnActions> = {}) {
    const actions = { onComposePrompt: jest.fn(), beginPackageReview: jest.fn(), viewerAccount: "9", ...more };
    return render(
      <MemoryRouter>
        <AgentTurn turn={turn} attachment={attachment} tint="" meta={null} actions={actions} />
      </MemoryRouter>,
    );
  }

  it("hands the card its node's name, each row's Undo, and why a fix was not undone as the chat keeps it", async () => {
    const onUndoChange = jest.fn().mockResolvedValue(answerTo(UNDO_ONE));
    renderTurn(
      { role: "agent", text: "I fixed 7 places.", content: [SEVEN_FIXES] },
      {
        onUndoChange,
        refusalOf: (id) => (id === "change-1#2" ? BUILDS_ON : null),
        nodeNameOf: (id) => (id === NODE.id ? "West Loop sidewalks" : null),
      },
    );

    expect(title()).toBe("7 fixes in West Loop sidewalks");
    expect(within(rowOf(2)).getByRole("alert")).toHaveTextContent(BUILDS_ON);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    await clicks(undoOf(5));
    expect(onUndoChange.mock.calls).toEqual([["change-1", false, 5]]);
  });

  it("a call that failed has no card, and the line under the reply says why in plain words", () => {
    renderTurn({
      role: "agent",
      text: "The map needs a Map Editor first.",
      execution: {
        toolCalls: [{ tool: "network.fix", status: "error", reason: "West Loop map has no Map Editor above it" }],
      } as AgentSessionTurn["execution"],
    });

    expect(screen.queryByRole("group", { name: /^Change: / })).toBeNull();
    expect(
      screen.getByText("Fixing a network of lines failed: West Loop map has no Map Editor above it"),
    ).toBeInTheDocument();
  });
});

test("their look is the boards', in the palette's tokens and a change card's own parts", () => {
  const css = fs.readFileSync(
    path.resolve(__dirname, "../../components/agents/content/AgentReviewCard.module.css"),
    "utf8",
  );
  const value = (selector: string, property: string) => declaredValue(css, selector, property);

  // White blocks on the card, a hairline between two fixes and none over the first.
  for (const block of [".networkFixes", ".networkSave", ".networkNext"]) {
    expect(value(block, "background")).toBe("var(--curio-card-bg)");
    expect(value(block, "border-radius")).toBe("8px");
  }
  expect(value(".networkFix + .networkFix", "border-top")).toBe("1px solid var(--curio-border)");
  expect(value(".networkFix", "border-top")).toBeUndefined();
  // A row's Undo is small, and stays whole beside a long title, which wraps.
  expect(value(".networkFixUndo", "height")).toBe("20px");
  expect(value(".networkFixUndo", "border")).toBe("1px solid var(--curio-border)");
  expect(value(".networkFixUndo", "flex")).toBe("none");
  expect(value(".networkFixTitle", "flex")).toBe("1");
  for (const words of [".networkFixTitle", ".networkFixWhy", ".networkLine", ".networkSaveText", ".networkNext"]) {
    expect(value(words, "overflow-wrap")).toBe("anywhere");
  }
  // The names of a save's rows are in one column, and its next steps have a
  // heading in small capitals.
  expect(value(".networkSave", "display")).toBe("grid");
  expect(value(".networkSaveName", "color")).toBe("var(--curio-text-secondary)");
  expect(value(".networkNextHead", "text-transform")).toBe("uppercase");
  expect(value(".networkNextHead", "font-weight")).toBe("700");
});
