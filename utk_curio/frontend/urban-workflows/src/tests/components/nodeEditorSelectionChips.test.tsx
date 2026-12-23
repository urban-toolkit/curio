/**
 * What the hover of a selection chip reads in a node's editor: the rows its
 * tag's ids pick in the view, once the view has drawn, or, where people select
 * a map's tiles, the first tiles the tag holds, which the view's document says
 * and no rows do.
 *
 * CodeEditor is stubbed to hand the test the previews its chips show.
 */
import React from "react";
import { act, render, waitFor } from "@testing-library/react";

const mockFlow: { nodes: any[]; edges: any[] } = { nodes: [], edges: [] };
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ dashboardOn: false, markDirty: jest.fn(), markNodeStale: jest.fn(), ...mockFlow }),
}));

const mockEditor: { chipPreviews: ChipPreviewSource | null } = { chipPreviews: null };
jest.mock("../../components/editing/CodeEditor", () => ({
  __esModule: true,
  default: ({ chipPreviews }: any) => {
    mockEditor.chipPreviews = chipPreviews;
    return null;
  },
}));

import NodeEditor from "../../components/editing/NodeEditor";
import type { ChipPreviewSource } from "../../components/editing/widgets/chipPreviewSource";
import { CURIO_UNIVERSAL_NODE_TYPE } from "../../constants";
import type { SelectionTag } from "../../utils/references/selectionTags";
import { resetViewSelections } from "../../utils/references/viewSelections";

const IDS = ["17/33632/48716", "17/33633/48716", "17/33632/48717", "17/33633/48717"];
const PHOTO = { source: { urlTemplate: "input_0", attribution: "" }, isPick: true, pickZoom: 17 };

/** A view of the dataflow: an Autark node of the document *spec*. */
const autark = (id: string, spec: unknown) => ({
  id,
  type: CURIO_UNIVERSAL_NODE_TYPE,
  data: { nodeId: id, nodeType: "curio.builtin/autk-grammar@1", title: id, defaultCode: JSON.stringify(spec) },
});

/** What the chip of *tag* shows of its view's rows on hover, in the editor of a node that holds the tag. */
async function hovered(tag: SelectionTag) {
  render(
    <NodeEditor
      {...({
        setSendCodeCallback: jest.fn(),
        setOutputCallback: jest.fn(),
        data: { nodeId: "t", inputSlots: [], outputCallback: jest.fn(), selections: [tag] },
        output: { code: "", content: "" },
        nodeType: "curio.builtin/python-computation",
        readOnly: false,
        code: true,
        grammar: false,
        widgets: true,
        defaultValue: "",
      } as any)}
    />,
  );
  const read = () => mockEditor.chipPreviews!.get().data.selections?.[tag.name].rows;
  expect(read()).toBeUndefined();
  act(() => mockEditor.chipPreviews!.load(`selection ${tag.name}`));
  await waitFor(() => expect(read()).toBeDefined());
  return read();
}

beforeEach(() => {
  resetViewSelections();
  mockEditor.chipPreviews = null;
  mockFlow.nodes = [
    autark("photo", { map: { basemap: PHOTO, layerRefs: [] } }),
    autark("both", {
      map: { id: "photo", basemap: PHOTO, layerRefs: [] },
      plot: { id: "areas", dataRef: "input_1", mark: "bar" },
    }),
  ];
});

test("a tag on a map's tiles shows its first three, though the map has drawn nothing", async () => {
  const first = { columns: ["tile_id"], rows: IDS.slice(0, 3).map((tile_id) => ({ tile_id })) };
  expect(await hovered({ name: "tiles", node: "photo", column: "tile_id", ids: IDS })).toEqual(first);
});

test("so does one on the map of a node of several views, or on that node", async () => {
  const first = { columns: ["tile_id"], rows: IDS.slice(0, 3).map((tile_id) => ({ tile_id })) };
  expect(await hovered({ name: "tiles", node: "both", view: "photo", column: "tile_id", ids: IDS })).toEqual(first);
  expect(await hovered({ name: "tiles", node: "both", column: "tile_id", ids: IDS })).toEqual(first);
});

test("one on the plot beside it waits for the plot's rows", async () => {
  expect(await hovered({ name: "tiles", node: "both", view: "areas", column: "tile_id", ids: IDS })).toBeNull();
});
