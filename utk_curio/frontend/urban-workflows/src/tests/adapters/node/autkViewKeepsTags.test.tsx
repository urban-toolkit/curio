/**
 * The selection tags on an Autark node that stay as it draws again: those whose
 * map tiles its draw selected again, which autkGrammarBehavior says as it draws
 * (`onTagsKept`). The node is the one the canvas registers for `autk-grammar`
 * (registry/builtinBehaviors), its draw stubbed here; what the draw says is
 * autkTilePicksNode.test.tsx, and a draw that says nothing, which empties every
 * tag, autkViewClearsTags.test.tsx.
 */
// The built-in behaviors pull in vega and vega-lite, whose ESM Jest's default
// transform skips; this suite never compiles a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

// The draw autkGrammarBehavior runs, which each test has say what it keeps.
type Says = (kept: Array<{ view?: string; column: string }> | null, told?: unknown) => void;
let mockSays: Says = () => {};
let mockDraw: () => Promise<void> = async () => {};
jest.mock("../../../adapters/node/autkGrammarBehavior", () => ({
  useAutkGrammarBehavior: (_data: unknown, _nodeState: unknown, options: { onTagsKept: Says }) => {
    mockSays = options.onTagsKept;
    return { applyGrammar: () => mockDraw() };
  },
}));
const mockClear = jest.fn();
jest.mock("../../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ clearSelectionTagsOf: mockClear }),
}));

import { act, renderHook } from "@testing-library/react";
import { getBehavior } from "../../../registry/behaviorRegistry";
import "../../../registry/builtinBehaviors";

const SPEC = JSON.stringify({ map: { basemap: { source: "osmLight", isPick: true, pickZoom: 19 } } });
const ON_TILES = [{ view: undefined, column: "tile_id" }];
const REPORT = { autk_selection: { type: "POINT", data: [{ tile_id: "19/1/2" }], tileZoom: 19, priority: 1, drawnAgain: true } };

/** The Autark node as the canvas renders it. */
function autarkNode() {
  const useBehavior = getBehavior("autk-grammar")!;
  const data: any = { nodeId: "map", interactionsCallback: jest.fn(), outputCallback: jest.fn() };
  const nodeState: any = { code: SPEC, setOutput: jest.fn() };
  return renderHook(() => useBehavior(data, nodeState));
}
const run = (node: ReturnType<typeof autarkNode>) => act(async () => { await node.result.current.applyGrammar!(SPEC); });

beforeEach(() => {
  mockClear.mockClear();
  mockDraw = async () => {};
});

describe("an Autark node whose draw selects its tags' map tiles again", () => {
  test("empties its other tags at once, with the report that holds the tiles, and nothing as its run ends", async () => {
    let clearedAtTheDraw: unknown[][] = [];
    mockDraw = async () => {
      mockSays(ON_TILES, REPORT);
      clearedAtTheDraw = [...mockClear.mock.calls];
      await Promise.resolve();
    };
    await run(autarkNode());
    expect(clearedAtTheDraw).toEqual([["map", ON_TILES, REPORT]]);
    expect(mockClear).toHaveBeenCalledTimes(1);
  });

  test("empties them all where the draw selected none again", async () => {
    mockDraw = async () => mockSays([], REPORT);
    await run(autarkNode());
    expect(mockClear.mock.calls).toEqual([["map"]]);
  });

  test("leaves them to the run that waits behind the draw under way", async () => {
    const node = autarkNode();
    mockDraw = async () => mockSays(null);
    await run(node);
    expect(mockClear).not.toHaveBeenCalled();
    // The next one speaks for itself.
    mockDraw = async () => {};
    await run(node);
    expect(mockClear.mock.calls).toEqual([["map"]]);
  });

  test("empties none once it left the page", async () => {
    const node = autarkNode();
    await run(node);
    mockClear.mockClear();
    node.unmount();
    act(() => mockSays(ON_TILES, REPORT));
    expect(mockClear).not.toHaveBeenCalled();
  });
});
