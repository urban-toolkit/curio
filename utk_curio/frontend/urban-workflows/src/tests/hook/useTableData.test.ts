/**
 * useTableData's createTableData, which builds a Data Pool tab's rows as they
 * are read (utils/rowSource), is one function for every render. The pool
 * keeps its table while its output, its tabs and its active tab stay as they
 * are (adapters/node/dataPoolBehavior), and its body shows the server's
 * preview until that table changes (adapters/node/components/DataPoolContent):
 * a new function in each render made a new table in each render.
 *
 * A read the server refused in words is the pool's error, in those words,
 * which its node's line shows; any other failed read drops its tab, as before.
 */
import { act, renderHook } from "@testing-library/react";
import type { INodeData } from "../../types";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ workflowNameRef: { current: "wf" } }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../services/api", () => ({ fetchData: jest.fn() }));

import useTableData from "../../hook/useTableData";

const api = jest.requireMock("../../services/api") as { fetchData: jest.Mock };

/** What a pool whose one input names the artifact *path* comes to once it
 * read it: its outcome and its tabs. */
async function readBy(path: string) {
  const data = { nodeId: "pool", input: { path, dataType: "list" } } as unknown as INodeData;
  const { result } = renderHook(() => useTableData({ data }));
  let outcome: unknown;
  await act(async () => {
    outcome = await result.current.processDataAsync();
  });
  return { outcome, tabs: result.current.tabData };
}

test("a read the server refused in words is the pool's error, in those words", async () => {
  const words = "Error loading artifact: This output holds more than 256 MiB of JSON, more than Curio reads.";
  api.fetchData.mockRejectedValueOnce(new Error(words));

  expect(await readBy("art-big")).toEqual({ outcome: { code: "error", content: words }, tabs: [] });
});

test("any other failed read drops its tab, as before", async () => {
  api.fetchData.mockRejectedValueOnce(new Error("Failed to fetch file http://backend.test/get?fileName=art-x: Bad Gateway"));

  expect(await readBy("art-x")).toEqual({ outcome: { code: "success", content: "" }, tabs: [] });
});

test("createTableData is the same function after a render whose inputs did not change", () => {
  const input = { path: "art-trees", dataType: "dataframe" };
  const { result, rerender } = renderHook(
    ({ data }: { data: INodeData }) => useTableData({ data }),
    { initialProps: { data: { nodeId: "pool", input } as unknown as INodeData } },
  );
  const first = result.current.createTableData;

  // The node drawn again, its data a new object that holds the same input.
  rerender({ data: { nodeId: "pool", input } as unknown as INodeData });

  expect(result.current.createTableData).toBe(first);
});
