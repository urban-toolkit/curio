/**
 * A Data Pool's body shows the server's preview of its input, the first 100
 * rows `/get-preview` reads, once that has come (adapters/node/components/
 * DataPoolContent). Only a selection that reaches the pool switches it to the
 * pool's own table, with the flags the selection set: a chart's, or a linked
 * pool's, propagated to it. Nothing else does: not a redraw, not the pool's
 * read of its input (`/get`), whether it lands before the preview or after it,
 * nor Run All's reset of the pool's output and its read of the input again. A
 * new input shows its own preview again, after a selection too.
 *
 * Any change in the dataflow draws every node again. Each redraw used to build
 * the pool's table anew (hook/useTableData), and so did each read of its
 * input, and each new table switched the body to the pool's own table, with
 * its `interacted` column of 0s: what a frame of the pool showed depended on
 * when it was taken, and on which of the two reads landed last.
 */
import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import type { NodeBehaviorData, UseNodeStateReturn } from "../../../registry/types";
import { VisInteractionType } from "../../../constants";

jest.mock("reactflow", () => ({ useEdges: () => [] }));
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ nodeExecStatus: {}, workflowNameRef: { current: "wf" }, updateDataNode: jest.fn(), edges: [] }),
}));
jest.mock("../../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
const mockFetchData = jest.fn();
const mockFetchPreviewData = jest.fn();
jest.mock("../../../services/api", () => ({
  fetchData: (...a: any[]) => mockFetchData(...a),
  fetchPreviewData: (...a: any[]) => mockFetchPreviewData(...a),
}));
jest.mock("../../../services/nodeRuntimeReport", () => ({ reportNodeRuntime: jest.fn() }));

import { useDataPoolBehavior } from "../../../adapters/node/dataPoolBehavior";

const names = (prefix: string, count: number) => Array.from({ length: count }, (_, i) => `${prefix} ${i}`);

/** Two tables a node returned, each the same object in every render. */
const TREES = { path: "art-trees", dataType: "dataframe" };
const PARKS = { path: "art-parks", dataType: "dataframe" };

/**
 * What the server answers for each: `/get` reads the whole table, and
 * `/get-preview` its first 100 rows and how many it has. The two answers hold
 * other rows here, so that each check says which of them the body shows.
 */
const SERVED: Record<string, { read: string[]; preview: string[]; total: number }> = {
  "art-trees": { read: names("read", 3), preview: names("preview", 100), total: 200 },
  "art-parks": { read: names("new read", 3), preview: names("new preview", 100), total: 300 },
};
const readOf = (id: string) => ({ dataType: "dataframe", data: { name: [...SERVED[id].read] } });
const previewOf = (id: string) => ({
  dataType: "dataframe",
  data: { name: [...SERVED[id].preview] },
  preview: true,
  previewRows: 100,
  totalRows: SERVED[id].total,
});

/** A chart linked to the pool selects the first row. */
const PICKED = [{
  nodeId: "chart",
  details: { highlight: { type: VisInteractionType.POINT, data: [0], priority: 1 } },
  priority: 1,
}];

/** A pool linked to this one hands on the flag of the first row. */
const LINKED = { 0: "1" };

/** The next answer for an artifact, held back until the test lets it go. */
const heldReads = new Map<string, Promise<unknown>>();
const heldPreviews = new Map<string, Promise<unknown>>();

function takeHeld(held: Map<string, Promise<unknown>>, id: string): Promise<unknown> | undefined {
  const answer = held.get(id);
  held.delete(id);
  return answer;
}

/** Holds the next answer *held* gives for *id*: the returned function lets it go. */
function hold(held: Map<string, Promise<unknown>>, id: string, answer: unknown): () => Promise<void> {
  let release: () => void = () => {};
  held.set(id, new Promise((resolve) => { release = () => resolve(answer); }));
  return async () => {
    await act(async () => {
      release();
    });
  };
}

beforeEach(() => {
  heldReads.clear();
  heldPreviews.clear();
  mockFetchData.mockReset();
  mockFetchData.mockImplementation((id: string) => takeHeld(heldReads, id) ?? Promise.resolve(readOf(id)));
  mockFetchPreviewData.mockReset();
  mockFetchPreviewData.mockImplementation((id: string) => takeHeld(heldPreviews, id) ?? Promise.resolve(previewOf(id)));
});

function nodeState(): UseNodeStateReturn {
  return {
    output: { code: "", content: "", outputType: "" },
    setOutput: jest.fn(),
    code: "",
    setCode: jest.fn(),
    templateData: {},
    setSendCodeCallback: jest.fn(),
  } as unknown as UseNodeStateReturn;
}

/** The behavior the pool's node drew with last, as UniversalNode holds it. */
let drawn: ReturnType<typeof useDataPoolBehavior> | null = null;

/** The pool's node: its data a new object in each render, as the flow hands it on. */
function Pool({ input = TREES, interactions, propagation }: {
  input?: unknown;
  interactions?: unknown;
  propagation?: Record<number, string>;
}) {
  const data = {
    nodeId: "pool",
    nodeType: "curio.builtin/data-pool@1",
    projectId: "flow-1",
    input,
    interactions,
    ...(propagation ? { propagation, newPropagation: true } : {}),
    outputCallback: jest.fn(),
    propagationCallback: jest.fn(),
    interactionsCallback: jest.fn(),
  } as unknown as NodeBehaviorData;
  const behavior = useDataPoolBehavior(data, nodeState());
  drawn = behavior;
  return <>{behavior.contentComponent}</>;
}

/** The table's column names, the cells of each of its rows, and what it says of the rows it leaves out. */
const columns = () => Array.from(document.querySelectorAll("thead th")).map((cell) => cell.textContent);
const rows = () => Array.from(document.querySelectorAll("tbody tr"))
  .map((row) => Array.from(row.querySelectorAll("td")).map((cell) => cell.textContent));
const rowNotice = () => screen.queryByTestId("tabular-preview-row-notice")?.textContent ?? null;
const noticeOf = (id: string) => `Showing first 100 of ${SERVED[id].total} rows`;

/** What the body says of the server's preview, for a capture to wait on. */
const previewState = () => document.querySelector("[data-curio-preview]")?.getAttribute("data-curio-preview") ?? null;

/** The body shows the server's preview of artifact *id*: its rows and its count, with no flags. */
function expectThePreviewOf(id: string) {
  expect(columns()).toEqual(["name"]);
  expect(rows()).toEqual(SERVED[id].preview.map((name) => [name]));
  expect(rowNotice()).toBe(noticeOf(id));
}

/** The body shows the pool's own table of artifact *id*, with these flags. */
function expectTheOwnTableOf(id: string, flags: string[]) {
  expect(columns()).toEqual(["name", "interacted"]);
  expect(rows()).toEqual(SERVED[id].read.map((name, i) => [name, flags[i]]));
  expect(rowNotice()).toBeNull();
}

/** The pool on TREES, once it shows the preview of it. */
async function poolShowingThePreview() {
  const view = render(<Pool />);
  expect(await screen.findByText(noticeOf("art-trees"))).toBeInTheDocument();
  expectThePreviewOf("art-trees");
  return view;
}

test("a redraw that changes nothing keeps the preview: no interacted column, the preview's rows and its row notice", async () => {
  const { rerender } = await poolShowingThePreview();

  // The pool drawn again with the same output.
  await act(async () => {
    rerender(<Pool />);
  });

  expectThePreviewOf("art-trees");
  // The same input, read once and previewed once.
  expect(mockFetchData).toHaveBeenCalledTimes(1);
  expect(mockFetchPreviewData).toHaveBeenCalledTimes(1);
});

type Answer = "preview" | "read";
const ORDERS: [string, Answer[]][] = [
  ["its preview first, then its read", ["preview", "read"]],
  ["its read first, then its preview", ["read", "preview"]],
];

test.each(ORDERS)("a new input shows its own preview whichever of its two answers lands last: %s", async (_, order) => {
  const { rerender } = await poolShowingThePreview();
  const release: Record<Answer, () => Promise<void>> = {
    read: hold(heldReads, "art-parks", readOf("art-parks")),
    preview: hold(heldPreviews, "art-parks", previewOf("art-parks")),
  };

  await act(async () => {
    rerender(<Pool input={PARKS} />);
  });
  // Neither answer has come: the preview is on its way, and the preview of
  // the input before is not shown for it.
  expect(screen.getByText("Loading preview...")).toBeInTheDocument();
  expect(screen.queryByText("preview 0")).toBeNull();

  for (const answer of order) await release[answer]();

  await waitFor(() => expect(drawn?.outputOverride?.content).toMatchObject({ filename: "art-parks" }));
  expectThePreviewOf("art-parks");
});

test("Run All's reset of a pool that shows its preview keeps the preview once the run's output lands", async () => {
  await poolShowingThePreview();
  const reread = hold(heldReads, "art-trees", readOf("art-trees"));

  // Run All triggers the pool as UniversalNode does: the pool's output says it
  // runs, then the pool reads its input again.
  await act(async () => {
    drawn!.setOutputCallbackOverride({ code: "exec", content: "" });
    void drawn!.sendCodeOverride("");
  });
  expectThePreviewOf("art-trees");

  await reread();
  await waitFor(() => expect(drawn?.outputOverride).toMatchObject({ code: "success" }));

  expectThePreviewOf("art-trees");
  expect(mockFetchData).toHaveBeenCalledTimes(2);
  expect(mockFetchPreviewData).toHaveBeenCalledTimes(1);
});

test("a selection shows the pool's own table with the flags the selection set", async () => {
  const { rerender } = await poolShowingThePreview();

  await act(async () => {
    rerender(<Pool interactions={PICKED} />);
  });

  expectTheOwnTableOf("art-trees", ["1", "0", "0"]);
});

test("a linked pool's selection, handed on to this pool, shows its own table with the flags it set", async () => {
  const { rerender } = await poolShowingThePreview();

  await act(async () => {
    rerender(<Pool propagation={LINKED} />);
  });

  await waitFor(() => expectTheOwnTableOf("art-trees", ["1", "0", "0"]));
  expect(mockFetchData).toHaveBeenCalledTimes(2);
});

test("a new input after a selection shows the new input's preview", async () => {
  const { rerender } = await poolShowingThePreview();
  await act(async () => {
    rerender(<Pool interactions={PICKED} />);
  });
  expectTheOwnTableOf("art-trees", ["1", "0", "0"]);
  const release = {
    read: hold(heldReads, "art-parks", readOf("art-parks")),
    preview: hold(heldPreviews, "art-parks", previewOf("art-parks")),
  };

  await act(async () => {
    rerender(<Pool input={PARKS} interactions={PICKED} />);
  });
  await release.preview();
  await release.read();

  await waitFor(() => expect(drawn?.outputOverride?.content).toMatchObject({ filename: "art-parks" }));
  expectThePreviewOf("art-parks");
});

test("while the preview of its input is on its way, the body says so, for a capture to wait on", async () => {
  const release = hold(heldPreviews, "art-trees", previewOf("art-trees"));
  render(<Pool />);

  // The pool's own table, under "Loading preview...", until the preview comes.
  await waitFor(() => expect(rows()).toEqual(SERVED["art-trees"].read.map((name) => [name, "0"])));
  expect(screen.getByText("Loading preview...")).toBeInTheDocument();
  expect(previewState()).toBe("loading");

  await release();

  expectThePreviewOf("art-trees");
  expect(screen.queryByText("Loading preview...")).toBeNull();
  expect(previewState()).toBe("shown");
});
