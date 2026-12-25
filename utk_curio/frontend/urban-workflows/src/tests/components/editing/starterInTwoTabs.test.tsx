/**
 * Two tabs that write the starter of one new node. A node just dropped has no
 * code in the dataflow's doc: the tab it was dropped in and every other open
 * tab whose account has the node's package each write its starter, once the
 * starters the tab asked for arrive. When they arrive after the node's editor
 * is on screen, the editor is already waiting for the node's code
 * (`useYMonacoBinding`). However the two tabs' changes meet, and whatever line
 * ends their editors keep, the node holds its starter once. What a person
 * types into the node, a node saved with no code and Ctrl+Z over typing work
 * as in one tab.
 *
 * Each tab is the two hooks of a code editor, as `CodeEditor` uses them: the
 * starter is written into the editor by `useMonacoExternalValue`. y-monaco is
 * stubbed with what it does here: the doc's text goes into the editor as it
 * binds, and from then on a change of either goes into the other.
 */
import React, { useEffect } from "react";
import { act, render } from "@testing-library/react";
import * as Y from "yjs";

jest.mock("y-monaco", () => ({
  MonacoBinding: class {
    private busy = false;
    private readonly stop: () => void;
    constructor(ytext: any, model: any) {
      if (model.getValue() !== ytext.toString()) model.setValue(ytext.toString());
      const oneWay = (write: any) => () => {
        if (this.busy) return;
        this.busy = true;
        try {
          write();
        } finally {
          this.busy = false;
        }
      };
      const intoTheEditor = oneWay(() => model.setValue(ytext.toString()));
      const intoTheDoc = oneWay(() => {
        const typed = model.getValue();
        ytext.doc.transact(() => {
          ytext.delete(0, ytext.length);
          ytext.insert(0, typed);
        }, this);
      });
      ytext.observe(intoTheEditor);
      const listening = model.onDidChangeContent(intoTheDoc);
      this.stop = () => {
        ytext.unobserve(intoTheEditor);
        listening.dispose();
      };
    }
    destroy() {
      this.stop();
    }
  },
}));

import { useYMonacoBinding } from "../../../components/editing/useYMonacoBinding";
import { useMonacoExternalValue } from "../../../hook/useMonacoExternalValue";
import { DataflowDocContext } from "../../../providers/collab/docContext";
import { dataflowToDoc } from "../../../providers/collab/docMapping";
import { DataflowDocProvider } from "../../../providers/collab/docProvider";

const MONACO = { KeyMod: { CtrlCmd: 2048, Shift: 1024 }, KeyCode: { KeyZ: 56, KeyY: 55 } };
const NODE = "dropped";
const STARTER = "return [!! limit !!] * 2\n";

/** An editor that shows nothing yet; its model tells its listeners of every
 *  change. What is written into it gets *lineEnds*, its own line ends. */
function emptyEditor(lineEnds: string) {
  let shown = "";
  const listeners = new Set<() => void>();
  const actions: { id: string; run: () => void }[] = [];
  const model = {
    getValue: () => shown,
    setValue: (next: string) => {
      shown = next;
      Array.from(listeners).forEach((listener) => listener());
    },
    onDidChangeContent: (listener: () => void) => {
      listeners.add(listener);
      return { dispose: () => listeners.delete(listener) };
    },
    getFullModelRange: () => ({ range: "full" }),
  };
  return {
    getModel: () => model,
    getValue: model.getValue,
    setValue: model.setValue,
    executeEdits: (_source: string, edits: any[]) => {
      model.setValue(edits[0].text.replace(/\n/g, lineEnds));
      return true;
    },
    addAction: (action: { id: string; run: () => void }) => {
      actions.push(action);
      return { dispose() {} };
    },
    onDidFocusEditorText: () => ({ dispose() {} }),
    onDidBlurEditorText: () => ({ dispose() {} }),
    hasTextFocus: () => false,
    /** A person presses Ctrl+Z in the editor. */
    undo: () => actions.find((action) => action.id === "curio.undoOwnTyping")!.run(),
  };
}

/** The node's code editor in one tab: *starter* is written into it as it
 *  arrives, and it is bound to the tab's doc. */
const NodeCode: React.FC<{ editor: any; starter?: string }> = ({ editor, starter }) => {
  const { baselineRef, attachEditor } = useMonacoExternalValue({
    externalValue: starter,
    onExternalApply: () => undefined,
  });
  useEffect(() => attachEditor(editor), [editor]);
  useYMonacoBinding(editor, MONACO, NODE, { canWrite: true, baselineRef });
  return null;
};

/** Let the binds that wait on y-monaco's import end. */
async function settle() {
  for (let i = 0; i < 5; i++) {
    await act(async () => {
      await Promise.resolve();
    });
  }
}

let providers: DataflowDocProvider[] = [];

afterEach(() => {
  providers.forEach((provider) => provider.destroy());
  providers = [];
});

/** The dataflow as every tab holds it, its node with *code* or with none. */
function dataflowWith(code: { content?: string }): Uint8Array {
  const doc = new Y.Doc();
  dataflowToDoc({
    name: "Two tabs",
    nodes: [{ id: NODE, type: "ai.test.flood-tools/depth", x: 0, y: 0, ...code }],
    edges: [],
  }, doc, "doc-two-tabs");
  return Y.encodeStateAsUpdate(doc);
}

/** The dataflow the node was just dropped on: the node has no code. */
const justDropped = () => dataflowWith({});

/** A tab of *dataflow*, the node's editor on screen, its starter yet to come. */
async function openTab(dataflow: Uint8Array, lineEnds = "\n") {
  const provider = new DataflowDocProvider("project-two-tabs", { canWrite: true });
  Y.applyUpdate(provider.doc, dataflow, provider);
  provider.synced = true;
  providers.push(provider);
  // The changes this tab made, one by one, for the test to bring to the other.
  const sent: Uint8Array[] = [];
  provider.doc.on("update", (update: Uint8Array, origin: unknown) => {
    if (origin !== provider) sent.push(update);
  });
  const editor = emptyEditor(lineEnds);
  const tree = (starter?: string) => (
    <DataflowDocContext.Provider value={{ provider, synced: true }}>
      <NodeCode editor={editor} starter={starter} />
    </DataflowDocContext.Provider>
  );
  const view = render(tree());
  await settle();
  /** The node's code in the tab's doc, as the doc keeps it. */
  const code = () => (provider.doc.getMap("nodes").get(NODE) as Y.Map<unknown>).get("content");
  return {
    sent,
    code,
    async starterArrives() {
      view.rerender(tree(STARTER));
      await settle();
    },
    async takes(updates: Uint8Array[]) {
      for (const update of updates) {
        act(() => Y.applyUpdate(provider.doc, update, provider));
        await settle();
      }
    },
    /** A person types until the editor holds *next*. */
    async types(next: string) {
      act(() => editor.setValue(next));
      await settle();
    },
    async undoes() {
      act(() => editor.undo());
      await settle();
    },
    /** The node's code in the tab's doc and in its editor. */
    holds() {
      return { doc: String(code()), editor: editor.getValue() };
    },
  };
}

test("a new node whose starter reaches two tabs late holds it once in both", async () => {
  const dataflow = justDropped();
  const ana = await openTab(dataflow);
  const bob = await openTab(dataflow);

  // Bob's starters arrive, and the first change his tab makes reaches Ana's.
  await bob.starterArrives();
  const [first, ...rest] = bob.sent.splice(0);
  await ana.takes([first]);
  // Hers arrive before the rest of his changes, if he made any more.
  await ana.starterArrives();
  await ana.takes(rest);
  await bob.takes(ana.sent.splice(0));

  expect(ana.holds()).toEqual({ doc: STARTER, editor: STARTER });
  expect(bob.holds()).toEqual({ doc: STARTER, editor: STARTER });
});

test("a new node whose starter lands in both tabs before either hears of the other holds it once too", async () => {
  const dataflow = justDropped();
  const ana = await openTab(dataflow);
  const bob = await openTab(dataflow);

  await ana.starterArrives();
  await bob.starterArrives();
  const hers = ana.sent.splice(0);
  await ana.takes(bob.sent.splice(0));
  await bob.takes(hers);

  expect(ana.holds()).toEqual({ doc: STARTER, editor: STARTER });
  expect(bob.holds()).toEqual({ doc: STARTER, editor: STARTER });
});

test("a new node whose starter two editors keep with other line ends, as on Windows, holds it once, as it was given", async () => {
  const dataflow = justDropped();
  const ana = await openTab(dataflow, "\r\n");
  const bob = await openTab(dataflow, "\r\n");

  // The two tabs' changes meet as in the first test.
  await bob.starterArrives();
  const [first, ...rest] = bob.sent.splice(0);
  await ana.takes([first]);
  await ana.starterArrives();
  await ana.takes(rest);
  await bob.takes(ana.sent.splice(0));

  expect(ana.holds()).toEqual({ doc: STARTER, editor: STARTER });
  expect(bob.holds()).toEqual({ doc: STARTER, editor: STARTER });
});

test("the first thing a person types into an empty node is its code, and Ctrl+Z takes it back", async () => {
  const bob = await openTab(justDropped());

  await bob.types("rows = 1\n");
  expect(bob.holds()).toEqual({ doc: "rows = 1\n", editor: "rows = 1\n" });

  await bob.undoes();
  expect(bob.holds()).toEqual({ doc: "", editor: "" });
});

test("a node saved with no code keeps its own text, which a starter goes into and Ctrl+Z empties", async () => {
  const bob = await openTab(dataflowWith({ content: "" }));
  const saved = bob.code();
  expect(saved).toBeInstanceOf(Y.Text);

  await bob.starterArrives();
  expect(bob.holds()).toEqual({ doc: STARTER, editor: STARTER });
  expect(bob.code()).toBe(saved);

  await bob.undoes();
  expect(bob.holds()).toEqual({ doc: "", editor: "" });
});

test("Ctrl+Z after typing over a starter that came late puts the starter back, and goes no further", async () => {
  const bob = await openTab(justDropped());
  await bob.starterArrives();
  await bob.types(`${STARTER}# mine\n`);
  expect(bob.holds().doc).toBe(`${STARTER}# mine\n`);

  await bob.undoes();
  await bob.undoes();
  expect(bob.holds()).toEqual({ doc: STARTER, editor: STARTER });
});
