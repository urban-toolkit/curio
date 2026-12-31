/**
 * Charts draw from a restored input without anyone pressing Play.
 *
 * A grammar node only ever drew when a Play called its `applyGrammar`. That is
 * why a reloaded dataflow showed empty chart boxes, and it is fatal on the
 * dashboard, which has no play button at all. `UniversalNode` now compiles a
 * chart the same way Play does (through `sendCode`, so widget markers are still
 * resolved first) when an input arrives.
 *
 * The rules are narrow on purpose, and each case below is one of them:
 *
 *  - A Vega chart, a package chart that draws with the Vega-Lite grammar (a
 *    chart of the Vega-Lite package), an Autark map (a document that draws a map
 *    or a plot) and a package's Autark map (Media's Mosaic Map) follow one rule,
 *    and the table below runs every case for each: draw whenever an input and a
 *    document are there, on either route, once per input. A selection, coming
 *    back through a Data Pool or across a direct interaction edge, is not a new
 *    input: the node highlights the matched rows in the view it has.
 *  - A starter the node chose from its input waits for a Play while somebody
 *    wires the node up, and is drawn when a load brought that input.
 *  - On a dashboard a tile also draws again with new values of its own
 *    widgets, a viewer's controls (#1117): once per new set of values, never
 *    twice in one tick, and a value set while it draws or while a run goes is
 *    drawn after. It also tells its page whether it has drawn, and which of the
 *    outputs it read name a raster that is gone (useDashboardRun).
 *  - An input or a value that lands while a draw only waits for the server,
 *    which prepares a map's tiles, is drawn at once, in that draw's place.
 *  - Only an Autark node, a package's too: it needs WebGPU; a data or compute
 *    step never draws on its own (on the dashboard their layers come from the
 *    Data Catalog); a pinned tile with no input draws once on the dashboard,
 *    and on the canvas a map draws once from the result its dataflow opened
 *    with, which is no run of it.
 *  - Code nodes: never. Their pane shows a run's stdout, which nothing restores,
 *    and running one would execute the user's code because a page was opened.
 */
import React from "react";
import { act, render } from "@testing-library/react";

const mockSendCode = jest.fn();
const mockSetOutput = jest.fn();
let mockDashboardOn = false;
// Why the dashboard's last run stopped short of the tiles (useDashboardRun).
let mockDashboardStopped: string | null = null;
// What a tile tells its page of its drawing (useDashboardRun).
const mockDashboardDrawn = jest.fn();
let mockFlowEdges: any[] = [];
let mockIsRunActive = false;
let mockServerRunActive = false;
let mockWebGpuSupported = true;
// What the node's behavior says of it: nothing, unless a test sets it.
let mockBehavior: Record<string, unknown> = {};
// A probe a test holds open, as a GPU that is slow to answer does. Every node
// asks the same memoised probe, so they all wait on this one answer.
let mockWebGpuAnswer: Promise<{ supported: boolean }> | null = null;
jest.mock("../../utils/webgpuSupport", () => ({
  detectWebGpuSupport: () => mockWebGpuAnswer ?? Promise.resolve({ supported: mockWebGpuSupported }),
}));

jest.mock("reactflow", () => ({
  Handle: () => null,
  useEdges: () => [],
  useUpdateNodeInternals: () => () => undefined,
}));
jest.mock("../../components/styles", () => ({
  NodeContainer: ({ children }: any) => <div>{children}</div>,
}));
jest.mock("../../components/editing/NodeEditor", () => {
  const React = require("react");
  return {
    __esModule: true,
    // Registers the play entry point on mount, exactly as the real editor does.
    default: ({ setSendCodeCallback }: any) => {
      React.useEffect(() => { setSendCodeCallback(mockSendCode); }, []);
      return null;
    },
  };
});
jest.mock("../../components/DescriptionModal", () => ({ __esModule: true, default: () => null }));
jest.mock("../../components/edges/OutputIcon", () => ({ OutputIcon: () => null }));
jest.mock("../../components/edges/InputIcon", () => ({ InputIcon: () => null }));
jest.mock("../../components/UnresolvedNode", () => ({ UnresolvedNode: () => null }));
jest.mock("../../components/agents/attach/NodeAgentBadges", () => ({ NodeAgentBadges: () => null }));
jest.mock("../../registry/nodeRegistry", () => {
  const descriptor = (id: string, grammar: boolean, ofAPackage: { grammarId?: string; behavior?: string } = {}) => ({
    id,
    hasCode: !grammar,
    hasGrammar: grammar,
    hasWidgets: true,
    ...(ofAPackage.grammarId ? { ...ofAPackage, source: "package" } : {}),
    adapter: {
      handles: [],
      editor: {},
      container: {},
      useNodeBehavior: () => mockBehavior,
    },
  });
  const byType: Record<string, any> = {
    "curio.builtin/vis-vega": descriptor("curio.builtin/vis-vega", true),
    "curio.builtin/autk-grammar": descriptor("curio.builtin/autk-grammar", true),
    "curio.builtin/python-computation": descriptor("curio.builtin/python-computation", false),
    // A package template that draws with the Vega-Lite grammar, as SCOUT
    // Comparison's charts do.
    "curio.vega-lite/lines-with-band": descriptor("curio.vega-lite/lines-with-band", true, { grammarId: "vega-lite" }),
    // A package template that behaves as the Autark node, as Media's Mosaic Map does.
    "curio.media/mosaic-map": descriptor("curio.media/mosaic-map", true, { grammarId: "autk-grammar", behavior: "autk-grammar" }),
  };
  return {
    getNodeDescriptor: (type: string) => byType[type],
    tryGetNodeDescriptor: (type: string) => byType[type],
    subscribeToRegistry: () => () => {},
  };
});
jest.mock("../../registry/registryReadiness", () => ({
  isRegistryReady: () => true,
  subscribeToRegistryReady: () => () => {},
}));
jest.mock("../../hook/useNodeState", () => {
  const React = require("react");
  return {
    useNodeState: (data: any) => {
      const [sendCode, setSendCode] = React.useState(undefined);
      return {
        // ``data.output`` lets a test start the node mid-compile, the state the
        // runner leaves it in.
        output: data.output ?? { code: "", content: "" },
        setOutput: mockSetOutput,
        code: data.code ?? "",
        setCode: () => {},
        sendCode,
        setSendCodeCallback: (fn: any) => setSendCode(() => fn),
        templateData: {},
        user: null,
        promptDescription: () => {},
        closeDescription: () => {},
        showDescriptionModal: false,
      };
    },
  };
});
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    signalNodeExecDone: () => {},
    dashboardOn: mockDashboardOn,
    dashboardStopped: mockDashboardStopped,
    dashboardDrawn: (...args: unknown[]) => mockDashboardDrawn(...args),
    edges: mockFlowEdges,
    isRunActive: mockIsRunActive,
    serverRunActive: mockServerRunActive,
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ lockedNodes: {} }),
}));

import UniversalNode from "../../components/UniversalNode";
import { markOnlyShown, markRestored } from "../../utils/restoredInput";
import { markSelectionEcho } from "../../utils/selectionEcho";

const VEGA = "curio.builtin/vis-vega";
const AUTARK = "curio.builtin/autk-grammar";
const PYTHON = "curio.builtin/python-computation";
/** A chart that draws with the Vega-Lite node's behavior from a package. */
const VEGA_TEMPLATE = "curio.vega-lite/lines-with-band";
/** A map that draws with the Autark node's behavior from a package. */
const AUTARK_TEMPLATE = "curio.media/mosaic-map";
const VEGA_SPEC = JSON.stringify({ mark: "bar" });
const MAP_SPEC = JSON.stringify({ map: { layerRefs: [] } });
const DATA_SPEC = JSON.stringify({ data: [{ type: "osm" }] });
const INPUT_A = { path: "art_a", dataType: "dataframe" };
const INPUT_B = { path: "art_b", dataType: "dataframe" };
/** A widget of the node's own, which its dashboard tile shows as a control. */
const OPACITY = { name: "opacity", type: "slider", label: "Opacity", default: 1, options: { min: 0.1, max: 1, step: 0.1 } };

function data(nodeType: string, extra: Record<string, unknown> = {}) {
  return { nodeId: "n1", nodeType, input: "", ...extra };
}

async function mount(nodeData: any) {
  let utils: ReturnType<typeof render>;
  await act(async () => {
    utils = render(<UniversalNode data={nodeData} isConnectable />);
  });
  return utils!;
}

async function rerenderWith(utils: ReturnType<typeof render>, nodeData: any) {
  await act(async () => {
    utils.rerender(<UniversalNode data={nodeData} isConnectable />);
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockDashboardOn = false;
  mockDashboardStopped = null;
  mockFlowEdges = [];
  mockIsRunActive = false;
  mockServerRunActive = false;
  mockWebGpuSupported = true;
  mockWebGpuAnswer = null;
  mockBehavior = {};
});

// The redraw rule, one table: every case runs for a Vega chart, for a package
// chart that draws with the Vega-Lite grammar (a chart of the Vega-Lite package),
// for an Autark map and for a package's. What only an Autark node does follows
// the table.
describe.each([
  ["a Vega chart", VEGA, VEGA_SPEC, "spec"],
  ["a package chart that draws with Vega-Lite", VEGA_TEMPLATE, VEGA_SPEC, "spec"],
  ["an Autark map", AUTARK, MAP_SPEC, "document"],
  ["a package's Autark map", AUTARK_TEMPLATE, MAP_SPEC, "document"],
])("%s", (_name, type, spec, docWord) => {
  const node = (extra: Record<string, unknown> = {}) => data(type, { code: spec, ...extra });
  // An Autark draw waits for its WebGPU probe, which answers asynchronously.
  const settle = () => act(async () => {});
  const open = async (nodeData: any) => {
    const utils = await mount(nodeData);
    await settle();
    return utils;
  };
  const next = async (utils: ReturnType<typeof render>, nodeData: any) => {
    await rerenderWith(utils, nodeData);
    await settle();
  };
  const wire = () => { mockFlowEdges = [{ id: "e", source: "up", target: "n1" }]; };

  test("draws from a restored input on the canvas, like a Play would", async () => {
    await open(node({ input: INPUT_A }));

    expect(mockSetOutput).toHaveBeenCalledWith({ code: "exec", content: "" });
    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledWith(spec);
  });

  test("says so of what is only shown here, which is no run of it, and not of new data or a Play", async () => {
    const shown = { ...INPUT_A };
    markOnlyShown(shown);
    const utils = await open(node({ input: shown }));
    expect(mockSetOutput).toHaveBeenLastCalledWith({ code: "exec", content: "", onlyShown: true });

    await next(utils, node({ input: INPUT_B }));
    expect(mockSetOutput).toHaveBeenLastCalledWith({ code: "exec", content: "" });

    await next(utils, node({ input: shown }));
    expect(mockSetOutput).toHaveBeenLastCalledWith({ code: "exec", content: "", onlyShown: true });
    await next(utils, node({ input: shown, triggerExec: 1 }));
    expect(mockSetOutput).toHaveBeenLastCalledWith({ code: "exec", content: "" });
    expect(mockSendCode).toHaveBeenCalledTimes(4);
  });

  test("and as a tile on the dashboard", async () => {
    mockDashboardOn = true;
    wire();

    await open(node({ input: INPUT_A, dashboardPinned: true }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("a wired tile draws when its input lands", async () => {
    mockDashboardOn = true;
    wire();
    const utils = await open(node({ dashboardPinned: true }));
    expect(mockSendCode).not.toHaveBeenCalled();

    await next(utils, node({ dashboardPinned: true, input: INPUT_A }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("the same input is never drawn twice", async () => {
    const utils = await open(node({ input: INPUT_A }));

    await next(utils, node({ input: INPUT_A }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("a new input draws again", async () => {
    // A node behind a Data Pool gets its rows when the pool's fetch lands.
    const utils = await open(node({ input: INPUT_A }));

    await next(utils, node({ input: INPUT_B }));

    expect(mockSendCode).toHaveBeenCalledTimes(2);
  });

  test("a selection coming back through a Data Pool highlights; it does not redraw", async () => {
    // Same rows, new `interacted` flags, highlighted in the view the node has.
    // Rebuilding it would throw its own selection away.
    const utils = await open(node({ input: INPUT_A }));

    await next(utils, node({ input: markSelectionEcho({ dataType: "dataframe", data: { a: [1] } }) }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("new data after a selection still draws", async () => {
    const utils = await open(node({ input: INPUT_A }));
    await next(utils, node({ input: markSelectionEcho({ dataType: "dataframe", data: { a: [1] } }) }));

    await next(utils, node({ input: INPUT_B }));

    expect(mockSendCode).toHaveBeenCalledTimes(2);
  });

  test("nor does one coming back on one of several inputs, until another of them brings new data", async () => {
    // A bundle of several inputs is made anew at every delivery.
    const inputs = (...data: unknown[]) => ({ dataType: "outputs", data });
    const echo = () => markSelectionEcho({ dataType: "dataframe", data: { a: [1] } });
    const utils = await open(node({ input: inputs(INPUT_A, INPUT_B) }));

    // One chart brushed: every move of the pointer comes back.
    await next(utils, node({ input: inputs(echo(), INPUT_B) }));
    const last = echo();
    await next(utils, node({ input: inputs(last, INPUT_B) }));
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    await next(utils, node({ input: inputs(last, INPUT_A) }));
    expect(mockSendCode).toHaveBeenCalledTimes(2);
  });

  test("a selection across a direct interaction edge highlights; it does not redraw", async () => {
    const utils = await open(node({ input: INPUT_A }));

    await next(utils, node({
      input: INPUT_A,
      interactions: [{ nodeId: "bars", type: "POINT", data: { selected: [0] }, source: "bars" }],
    }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("nothing to draw from, nothing drawn", async () => {
    // Drawing against no rows would replace the "connect something" message
    // with an empty frame and mark the node done.
    await open(node({ input: "" }));

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test(`no ${docWord}, nothing drawn`, async () => {
    // The starter arrives a beat later; drawing "" would throw on parse.
    await open(node({ code: "", input: INPUT_A }));

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test(`the ${docWord} the starter fill guessed is not drawn on its own`, async () => {
    // Wiring a fresh node to one that has already run: the input lands on an
    // empty buffer, the behavior writes a starter guessed from its columns,
    // and that arrives as a second render. Drawing it would run the node on
    // connect and pull the editor to its output pane while the author is
    // still typing the real one into it.
    const utils = await open(node({ code: "", input: INPUT_A }));

    await next(utils, node({ input: INPUT_A }));

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  describe(`a node opened with a starter ${docWord} nobody edited`, () => {
    const brought = (path: string) => {
      const input = { path, dataType: "dataframe" };
      markRestored(input);
      return input;
    };
    /** *input* lands in the empty editor, and the starter chosen from it a moment later. */
    const filled = async (input: unknown, more: Record<string, unknown> = {}) => {
      const utils = await open(node({ code: "", input, ...more }));
      expect(mockSendCode).not.toHaveBeenCalled();
      mockBehavior = { defaultValueOverride: spec, defaultValueIsStarter: true };
      await next(utils, node({ input, ...more }));
      return utils;
    };

    test("draws it once from the input the load brought", async () => {
      const input = brought("art_a");
      const utils = await filled(input);

      expect(mockSendCode).toHaveBeenCalledTimes(1);
      expect(mockSendCode).toHaveBeenCalledWith(spec);

      await next(utils, { ...node({ input }), output: { code: "exec", content: "" } });
      await next(utils, { ...node({ input }), output: { code: "success", content: "" } });
      expect(mockSendCode).toHaveBeenCalledTimes(1);
    });

    test("and once more when it comes back as it had drawn, by an Undo", async () => {
      const input = { ...INPUT_A };
      markOnlyShown(input);

      await filled(input, { drewBefore: true });

      expect(mockSendCode).toHaveBeenCalledTimes(1);
      expect(mockSetOutput).toHaveBeenLastCalledWith({ code: "exec", content: "", onlyShown: true });
    });

    test("not from a connection somebody draws to it since", async () => {
      await filled({ ...INPUT_A }, { drewBefore: true });

      expect(mockSendCode).not.toHaveBeenCalled();
    });

    test("not from the input of a connection somebody draws", async () => {
      await filled({ path: "art_a", dataType: "dataframe" });

      expect(mockSendCode).not.toHaveBeenCalled();
    });

    test("from several inputs only when the load brought them all", async () => {
      const together = (...data: unknown[]) => ({ dataType: "outputs", data });
      await filled(together(brought("art_a"), { path: "art_b", dataType: "dataframe" }));
      expect(mockSendCode).not.toHaveBeenCalled();

      mockBehavior = {};
      await filled(together(brought("art_a"), brought("art_b")));
      expect(mockSendCode).toHaveBeenCalledTimes(1);
    });

    test(`and a ${docWord} somebody types into the empty editor waits for a Play`, async () => {
      const input = brought("art_a");
      const utils = await open(node({ code: "", input }));

      await next(utils, node({ input }));

      expect(mockSendCode).not.toHaveBeenCalled();
    });
  });

  test(`but the next input draws, because the author has a ${docWord} by then`, async () => {
    const utils = await open(node({ code: "", input: INPUT_A }));
    await next(utils, node({ input: INPUT_A }));

    await next(utils, node({ input: INPUT_B }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledWith(spec);
  });

  test(`a reopened node is not held back that way, though its input lands before its ${docWord} (#711)`, async () => {
    // On a reopen the editor mounts on `{}` and floats it into the buffer
    // until Monaco loads and applies the saved document, and the restored
    // input lands in that window. The node was written with its document, so
    // nobody is wiring an empty node: it draws once the document is back.
    const utils = await open(node({ code: "{}", defaultCode: spec, input: INPUT_A }));
    expect(mockSendCode).not.toHaveBeenCalled();

    await next(utils, node({ defaultCode: spec, input: INPUT_A }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledWith(spec);
  });

  test(`a tile is never held back that way; it opens with its ${docWord} loaded`, async () => {
    // The dashboard has no author to interrupt, and a pinned tile's document
    // comes back from the save before its data does.
    mockDashboardOn = true;
    wire();
    const utils = await open(node({ code: "", input: INPUT_A, dashboardPinned: true }));

    await next(utils, node({ input: INPUT_A, dashboardPinned: true }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("a run in flight is left to draw the node itself", async () => {
    // The runner triggers the node it is running. Doing it here as well puts two
    // `sendCode` calls in one tick, which draw it twice. Before NodeEditor
    // counted its sends, each toggled the widgets pass: two toggles in a batch
    // cancelled, the marker round trip never happened, and the
    // node sat at "exec" until its watchdog. Found by the end-to-end run.
    mockIsRunActive = true;

    await open(node({ input: INPUT_A }));

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("a node already drawing is not asked again", async () => {
    await open({ ...node({ input: INPUT_A }), output: { code: "exec" } });

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("an input that lands while it draws is drawn once that draw ends", async () => {
    // New rows can land while the node still draws the last ones: a dashboard
    // map drawing one day when the next day's rows arrive. They wait for that
    // draw, as a widget's new value does (below), and are drawn once it ends.
    // Before, nothing drew them, and the node kept the rows it had drawn.
    const utils = await open(node({ input: INPUT_A }));
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    await next(utils, { ...node({ input: INPUT_B }), output: { code: "exec" } });
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    await next(utils, { ...node({ input: INPUT_B }), output: { code: "success", content: "" } });

    expect(mockSendCode).toHaveBeenCalledTimes(2);
    expect(mockSendCode).toHaveBeenLastCalledWith(spec);
  });

  test("but one that lands while that draw still waits for the server is drawn at once", async () => {
    // The server can take minutes to prepare a map's tiles, and the node says
    // that it only waits for them (`waits`): new rows end that wait.
    const waiting = { output: { code: "exec", content: "", waits: true } };
    const utils = await open(node({ input: INPUT_A }));
    await next(utils, { ...node({ input: INPUT_A }), ...waiting });
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    await next(utils, { ...node({ input: INPUT_B }), ...waiting });

    expect(mockSetOutput).toHaveBeenLastCalledWith({ code: "exec", content: "" });
    expect(mockSendCode).toHaveBeenCalledTimes(2);
    expect(mockSendCode).toHaveBeenLastCalledWith(spec);

    await next(utils, { ...node({ input: INPUT_B }), output: { code: "exec", content: "" } });
    await next(utils, { ...node({ input: INPUT_B }), output: { code: "success", content: "" } });
    expect(mockSendCode).toHaveBeenCalledTimes(2);
  });

  test("but a draw that ends on the input it drew is not drawn again", async () => {
    const utils = await open(node({ input: INPUT_A }));
    await next(utils, { ...node({ input: INPUT_A }), output: { code: "exec" } });

    await next(utils, { ...node({ input: INPUT_A }), output: { code: "success", content: "" } });

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("once the run ends, a restored input still draws", async () => {
    mockIsRunActive = true;
    const utils = await open(node({ input: INPUT_A }));
    expect(mockSendCode).not.toHaveBeenCalled();

    mockIsRunActive = false;
    await next(utils, node({ input: INPUT_A }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("but a node the run drew is not drawn again when it ends", async () => {
    // The run's own trigger records which input it drew, so the end of a Run
    // All does not redraw every node it just drew.
    mockIsRunActive = true;
    const utils = await open(node({ input: INPUT_A, triggerExec: 0 }));

    await next(utils, node({ input: INPUT_A, triggerExec: 1 }));
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    mockIsRunActive = false;
    await next(utils, node({ input: INPUT_A, triggerExec: 1 }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("an input a run on the server delivers waits for the run's browser part", async () => {
    // The browser part triggers the maps and charts it walks; drawing here as
    // well puts two `sendCode` calls on one node, as in the browser's own run.
    mockServerRunActive = true;
    const utils = await open(node({ input: "" }));

    await next(utils, node({ input: INPUT_A }));
    expect(mockSendCode).not.toHaveBeenCalled();

    // The browser part takes over in the tick the server's part ends, and its
    // trigger draws the node once.
    mockServerRunActive = false;
    mockIsRunActive = true;
    await next(utils, node({ input: INPUT_A, triggerExec: 1 }));
    mockIsRunActive = false;
    await next(utils, node({ input: INPUT_A, triggerExec: 1 }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("a node a run on the server leaves out draws its input once the run ends", async () => {
    mockServerRunActive = true;
    const utils = await open(node({ input: "" }));
    await next(utils, node({ input: INPUT_A }));
    expect(mockSendCode).not.toHaveBeenCalled();

    mockServerRunActive = false;
    await next(utils, node({ input: INPUT_A }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  // A tile's own widgets are a viewer's controls on a dashboard (#1117). The
  // server never runs a pinned node, so the page draws it with the new value.
  describe("its own widget's new value on a dashboard tile", () => {
    const tile = (value: number, extra: Record<string, unknown> = {}) =>
      node({ input: INPUT_A, dashboardPinned: true, widgets: [{ ...OPACITY, value }], ...extra });
    beforeEach(() => {
      mockDashboardOn = true;
      wire();
    });

    test("draws it again", async () => {
      const utils = await open(tile(1));
      expect(mockSendCode).toHaveBeenCalledTimes(1);

      await next(utils, tile(0.5));

      expect(mockSendCode).toHaveBeenCalledTimes(2);
      expect(mockSendCode).toHaveBeenLastCalledWith(spec);
    });

    test("the same values in a new list draw nothing", async () => {
      const utils = await open(tile(1));

      await next(utils, tile(1));

      expect(mockSendCode).toHaveBeenCalledTimes(1);
    });

    test("a new value and a new input in one render draw it once", async () => {
      // Two `sendCode` calls in one tick would draw it twice (and, before
      // NodeEditor counted its sends, cancelled each other, leaving the tile
      // at "exec").
      const utils = await open(tile(1));

      await next(utils, tile(0.5, { input: INPUT_B }));

      expect(mockSendCode).toHaveBeenCalledTimes(2);
    });

    test("a value set while it draws is drawn once that draw ends", async () => {
      const utils = await open(tile(1));

      await next(utils, tile(0.5, { output: { code: "exec" } }));
      expect(mockSendCode).toHaveBeenCalledTimes(1);

      await next(utils, tile(0.5, { output: { code: "success", content: "" } }));

      expect(mockSendCode).toHaveBeenCalledTimes(2);
    });

    test("but a value set while that draw still waits for the server is drawn at once", async () => {
      const waiting = { output: { code: "exec", content: "", waits: true } };
      const utils = await open(tile(1));
      await next(utils, tile(1, waiting));
      expect(mockSendCode).toHaveBeenCalledTimes(1);

      await next(utils, tile(0.5, waiting));

      expect(mockSendCode).toHaveBeenCalledTimes(2);
      expect(mockSendCode).toHaveBeenLastCalledWith(spec);
    });

    test("a value set while a viewer's run goes is drawn once the run ends", async () => {
      // The run's start re-renders the tile: NodeEditor writes the value into
      // the node's data in place, and the page's run flag is what comes next.
      const nodeData = tile(1);
      const utils = await open(nodeData);
      (nodeData as any).widgets[0] = { ...OPACITY, value: 0.5 };
      mockServerRunActive = true;
      await next(utils, { ...nodeData });
      expect(mockSendCode).toHaveBeenCalledTimes(1);

      mockServerRunActive = false;
      await next(utils, { ...nodeData });

      expect(mockSendCode).toHaveBeenCalledTimes(2);
    });

    test("on the canvas a new value draws nothing: the run it asks for does", async () => {
      mockDashboardOn = false;
      const utils = await open(tile(1));

      await next(utils, tile(0.5));

      expect(mockSendCode).toHaveBeenCalledTimes(1);
    });
  });

  // The page asks for a raster that is gone to be made again once every tile
  // has drawn (useDashboardRun), which each tells it.
  describe("what a dashboard's tile tells its page of its drawing", () => {
    const tile = (extra: Record<string, unknown> = {}) =>
      node({ defaultCode: spec, input: INPUT_A, dashboardPinned: true, ...extra });
    const EXEC = { output: { code: "exec", content: "" } };
    const ended = (output: Record<string, unknown> = {}) => ({ output: { code: "success", content: "", ...output } });
    const tells = (gone: string[] | null) => expect(mockDashboardDrawn).toHaveBeenLastCalledWith("n1", gone);
    beforeEach(() => {
      mockDashboardOn = true;
      wire();
    });

    test("that it has yet to draw, then which outputs it read name a raster that is gone", async () => {
      const utils = await open(tile());
      tells(null);
      await next(utils, tile(EXEC));
      tells(null);

      await next(utils, tile(ended({ gone: ["art_a"] })));

      tells(["art_a"]);
    });

    test("none once it has drawn all it read, or cannot draw for another reason", async () => {
      const utils = await open(tile());
      await next(utils, tile(EXEC));
      await next(utils, tile(ended()));
      tells([]);

      await next(utils, tile(EXEC));
      tells(null);
      await next(utils, tile(ended({ code: "error", content: "why it cannot be drawn" })));
      tells([]);
    });

    test("that it has yet to draw, while the input that came during its drawing waits", async () => {
      const utils = await open(tile());
      await next(utils, tile({ input: INPUT_B, ...EXEC }));

      await next(utils, tile({ input: INPUT_B, ...ended({ gone: ["art_a"] }) }));

      expect(mockSendCode).toHaveBeenCalledTimes(2);
      tells(null);
    });

    test("that it has yet to draw, while it shows only the outcome its load brought", async () => {
      await open(tile({ input: "", ...ended() }));

      tells(null);
    });

    test("nothing when it is not pinned, nor on a canvas", async () => {
      const drawn = async (extra: Record<string, unknown>) => {
        const utils = await open(tile(extra));
        await next(utils, tile({ ...extra, ...EXEC }));
        await next(utils, tile({ ...extra, ...ended({ gone: ["art_a"] }) }));
      };
      await drawn({ dashboardPinned: false });
      mockDashboardOn = false;
      await drawn({});

      expect(mockDashboardDrawn).not.toHaveBeenCalled();
    });
  });
});

describe.each([
  ["an Autark node", AUTARK],
  ["a package's Autark node", AUTARK_TEMPLATE],
])("only %s", (_name, type) => {
  const settle = () => act(async () => {});

  test("needs WebGPU: without it nothing is drawn on its own", async () => {
    mockWebGpuSupported = false;

    await mount(data(type, { code: MAP_SPEC, input: INPUT_A }));
    await settle();

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("but a dashboard's map runs without it, so its tile says why it cannot draw", async () => {
    // A visitor has no Play to press: "not drawn yet" would wait for nothing.
    // The run says so in the map's body, with no toast (autkGrammarBehavior).
    mockWebGpuSupported = false;
    mockDashboardOn = true;
    mockFlowEdges = [{ id: "e", source: "up", target: "n1" }];

    await mount(data(type, { code: MAP_SPEC, input: INPUT_A, dashboardPinned: true }));
    await settle();

    expect(mockSendCode).toHaveBeenCalledTimes(1);
  });

  test("not after the dashboard's run stopped short of the map: its tile names that step", async () => {
    mockWebGpuSupported = false;
    mockDashboardOn = true;
    mockDashboardStopped = '"Cast sun rays on the GPU" could not run in this browser.';
    mockFlowEdges = [{ id: "e", source: "up", target: "n1" }];

    await mount(data(type, { code: MAP_SPEC, input: INPUT_A, dashboardPinned: true }));
    await settle();

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("two inputs that land before WebGPU answers draw once", async () => {
    // A Data Pool hands its rows on with every fetch that lands, so a map can
    // get a second input while it waits. On a GPU that is slow to answer,
    // both arrive while the probe is still out. Each queued a draw on that one
    // answer, and both ran in one tick. Before NodeEditor counted its sends,
    // two `sendCode` calls in one tick cancelled each other in the widgets
    // pass: the map never ran, and sat at "exec" with "Not drawn yet" (the
    // dashboard tile on the arcade runners). Drawn once, it draws the newest.
    let answer!: (support: { supported: boolean }) => void;
    mockWebGpuAnswer = new Promise((resolve) => { answer = resolve; });
    const utils = await mount(data(type, { code: MAP_SPEC, input: INPUT_A }));
    await rerenderWith(utils, data(type, { code: MAP_SPEC, input: INPUT_B }));
    expect(mockSendCode).not.toHaveBeenCalled();

    await act(async () => { answer({ supported: true }); });

    expect(mockSetOutput).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledWith(MAP_SPEC);
  });

  test("a draw WebGPU's answer turns back leaves its input to be drawn once the run ends", async () => {
    // The probe can answer after a run started, and the draw it was asked for
    // then does not go. It used to count its input as drawn all the same, so
    // the end of the run drew nothing, and the map kept what it showed.
    let answer!: (support: { supported: boolean }) => void;
    mockWebGpuAnswer = new Promise((resolve) => { answer = resolve; });
    const utils = await mount(data(type, { code: MAP_SPEC, input: INPUT_A }));
    mockServerRunActive = true;
    await rerenderWith(utils, data(type, { code: MAP_SPEC, input: INPUT_A }));
    await act(async () => { answer({ supported: true }); });
    expect(mockSendCode).not.toHaveBeenCalled();

    mockServerRunActive = false;
    await rerenderWith(utils, data(type, { code: MAP_SPEC, input: INPUT_A }));
    await settle();

    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledWith(MAP_SPEC);
  });

  test("nor does that answer draw a map that draws by then", async () => {
    // A Play's click shows the map running before its run is seen here.
    let answer!: (support: { supported: boolean }) => void;
    mockWebGpuAnswer = new Promise((resolve) => { answer = resolve; });
    const utils = await mount(data(type, { code: MAP_SPEC, input: INPUT_A }));
    await rerenderWith(utils, data(type, { code: MAP_SPEC, input: INPUT_A, output: { code: "exec", content: "" } }));
    await act(async () => { answer({ supported: true }); });

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("a data or compute step is never run by an input or a page", async () => {
    // Those make layers. On the dashboard the layers come from the Data Catalog,
    // so running this would re-execute the data load for no reason.
    await mount(data(type, { code: DATA_SPEC, input: INPUT_A }));
    mockDashboardOn = true;
    await mount(data(type, { code: DATA_SPEC, dashboardPinned: true }));
    await settle();

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  test("an unwired pinned tile draws once on the dashboard", async () => {
    // Its document loads everything it draws, so no input will ever arrive.
    mockDashboardOn = true;

    await mount(data(type, { code: MAP_SPEC, dashboardPinned: true }));
    await settle();

    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockSendCode).toHaveBeenCalledWith(MAP_SPEC);
  });

  test("but not while a run is in flight", async () => {
    mockDashboardOn = true;
    mockIsRunActive = true;

    await mount(data(type, { code: MAP_SPEC, dashboardPinned: true }));

    expect(mockSendCode).not.toHaveBeenCalled();
  });

  describe("on a canvas that opens with results", () => {
    const STORED = "1700000000000_aaaa0001";
    /** A map as the load leaves it (hook/useCode): the result it shows, and the file that is in. */
    const opened = (extra: Record<string, unknown> = {}) => data(type, {
      code: MAP_SPEC, opensWith: STORED, output: { code: "success", content: `Saved to file: ${STORED}` }, ...extra,
    });
    /** One with no result of its own. */
    const openedWithNone = () => data(type, { code: MAP_SPEC, opensWith: "" });
    const FROM_ITS_RESULT = [{ code: "exec", content: "", opensWith: STORED }];
    const A_DRAW = [{ code: "exec", content: "" }];
    /** One of nothing new, which is no run of the map (utils/restoredInput). */
    const NO_RUN = [{ code: "exec", content: "", onlyShown: true }];

    test("an unwired map draws the result it was left with, once", async () => {
      const utils = await mount(opened());
      await settle();
      expect(mockSetOutput.mock.calls).toEqual([FROM_ITS_RESULT]);
      expect(mockSendCode.mock.calls).toEqual([[MAP_SPEC]]);

      await rerenderWith(utils, opened());
      await settle();
      expect(mockSendCode).toHaveBeenCalledTimes(1);
    });

    test("a wired one waits for its input, and draws the next one as ever", async () => {
      mockFlowEdges = [{ id: "e", source: "up", target: "n1" }];
      const utils = await mount(opened());
      await settle();
      expect(mockSendCode).not.toHaveBeenCalled();

      await rerenderWith(utils, opened({ input: INPUT_A }));
      await settle();
      await rerenderWith(utils, opened({ input: INPUT_B }));
      await settle();

      expect(mockSetOutput.mock.calls).toEqual([FROM_ITS_RESULT, A_DRAW]);
      expect(mockSendCode).toHaveBeenCalledTimes(2);
    });

    test("with no result of its own, a map of its basemap alone draws, and one with more to load waits for a run", async () => {
      await mount(openedWithNone());
      await settle();
      expect(mockSendCode).not.toHaveBeenCalled();

      mockBehavior = { drawsAlone: true };
      await mount(openedWithNone());
      await settle();
      expect(mockSetOutput.mock.calls).toEqual([NO_RUN]);
      expect(mockSendCode).toHaveBeenCalledTimes(1);
    });

    test("with nothing stored of the dataflow, no unwired map draws", async () => {
      mockBehavior = { drawsAlone: true };

      await mount(data(type, { code: MAP_SPEC }));
      await settle();

      expect(mockSendCode).not.toHaveBeenCalled();
    });

    test("not once the map ran, or a run is under way", async () => {
      await mount(opened({ output: { code: "success", content: "Drew 1 layer" } }));
      mockServerRunActive = true;
      const utils = await mount(opened());
      await settle();
      mockServerRunActive = false;
      await rerenderWith(utils, opened());
      await settle();

      expect(mockSendCode).not.toHaveBeenCalled();
    });

    test("nor without WebGPU, nor on a dashboard, whose tiles draw by their own rule", async () => {
      mockWebGpuSupported = false;
      await mount(opened());
      await settle();
      mockWebGpuSupported = true;
      mockDashboardOn = true;
      await mount(opened());
      await settle();
      expect(mockSendCode).not.toHaveBeenCalled();

      await mount(opened({ dashboardPinned: true }));
      await settle();
      expect(mockSetOutput.mock.calls).toEqual([A_DRAW]);
    });
  });

  test("an unwired pinned tile draws again with its own widget's new value (#1117)", async () => {
    mockDashboardOn = true;
    const tile = (value: number) =>
      data(type, { code: MAP_SPEC, dashboardPinned: true, widgets: [{ ...OPACITY, value }] });
    const utils = await mount(tile(1));
    await settle();
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    await rerenderWith(utils, tile(0.5));
    await settle();

    expect(mockSendCode).toHaveBeenCalledTimes(2);
    expect(mockSendCode).toHaveBeenLastCalledWith(MAP_SPEC);
  });

  test("two new values of a tile's own widget before WebGPU answers draw it once", async () => {
    // Each value asks for a draw, and both wait on the one probe: two
    // `sendCode` calls in one tick would draw it twice (and, before NodeEditor
    // counted its sends, cancelled each other: the map sat at "exec").
    mockDashboardOn = true;
    mockFlowEdges = [{ id: "e", source: "up", target: "n1" }];
    const tile = (value: number) =>
      data(type, { code: MAP_SPEC, input: INPUT_A, dashboardPinned: true, widgets: [{ ...OPACITY, value }] });
    const utils = await mount(tile(1));
    await settle();
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    let answer!: (support: { supported: boolean }) => void;
    mockWebGpuAnswer = new Promise((resolve) => { answer = resolve; });
    await rerenderWith(utils, tile(0.5));
    await rerenderWith(utils, tile(0.2));
    expect(mockSendCode).toHaveBeenCalledTimes(1);

    await act(async () => { answer({ supported: true }); });

    expect(mockSendCode).toHaveBeenCalledTimes(2);
  });

  test("a tile's new input has yet to draw as soon as it comes, while WebGPU's answer is out", async () => {
    // Told only as the drawing began, its page could start a run in between,
    // which would hold that drawing back (useDashboardRun).
    mockDashboardOn = true;
    mockFlowEdges = [{ id: "e", source: "up", target: "n1" }];
    const tile = (extra: Record<string, unknown> = {}) =>
      data(type, { code: MAP_SPEC, defaultCode: MAP_SPEC, input: INPUT_A, dashboardPinned: true, ...extra });
    const drew = { output: { code: "success", content: "" } };
    const utils = await mount(tile());
    await settle();
    await rerenderWith(utils, tile({ output: { code: "exec", content: "" } }));
    await rerenderWith(utils, tile(drew));
    expect(mockDashboardDrawn).toHaveBeenLastCalledWith("n1", []);

    mockWebGpuAnswer = new Promise(() => undefined);
    await rerenderWith(utils, tile({ ...drew, input: INPUT_B }));

    expect(mockSendCode).toHaveBeenCalledTimes(1);
    expect(mockDashboardDrawn).toHaveBeenLastCalledWith("n1", null);
  });

  test("a pinned map with no input tells its page of its drawing too, and a pinned data step has none", async () => {
    mockDashboardOn = true;
    const pinned = (spec: string, extra: Record<string, unknown> = {}) =>
      data(type, { code: spec, defaultCode: spec, dashboardPinned: true, ...extra });
    const drawnOnce = async (spec: string) => {
      const utils = await mount(pinned(spec));
      await settle();
      await rerenderWith(utils, pinned(spec, { output: { code: "exec", content: "" } }));
      await rerenderWith(utils, pinned(spec, { output: { code: "success", content: "" } }));
    };
    await drawnOnce(DATA_SPEC);
    expect(mockDashboardDrawn).not.toHaveBeenCalled();

    await drawnOnce(MAP_SPEC);

    expect(mockDashboardDrawn).toHaveBeenCalledWith("n1", null);
    expect(mockDashboardDrawn).toHaveBeenLastCalledWith("n1", []);
  });
});

describe("a code node", () => {
  test("is never run by opening a page", async () => {
    mockDashboardOn = true;

    await mount(data(PYTHON, { code: "return 1", input: INPUT_A, dashboardPinned: true }));

    expect(mockSendCode).not.toHaveBeenCalled();
  });
});
