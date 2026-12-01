/**
 * useTableData's createTableData, which builds a Data Pool tab's rows as they
 * are read (utils/rowSource), is one function for every render. The pool
 * keeps its table while its output, its tabs and its active tab stay as they
 * are (adapters/node/dataPoolBehavior), and its body shows the server's
 * preview until that table changes (adapters/node/components/DataPoolContent):
 * a new function in each render made a new table in each render.
 */
import { renderHook } from "@testing-library/react";
import type { INodeData } from "../../types";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ workflowNameRef: { current: "wf" } }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../services/api", () => ({ fetchData: jest.fn() }));

import useTableData from "../../hook/useTableData";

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
