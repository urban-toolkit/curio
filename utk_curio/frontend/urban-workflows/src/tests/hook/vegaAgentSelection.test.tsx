/**
 * An agent's selection in a Vega-Lite chart (the View Analyst's
 * `view.select`): the entry the dataflow holds for the chart's view goes into
 * the view the chart draws, by its point select over the entry's field, with
 * the store a click on those rows sets, so the chart draws the marks a click
 * draws, and the flow hears it marked as the agent's
 * (utils/references/agentSelections). A person's click takes its place in
 * that tab alone, until Show; taken off, the chart goes back to what it
 * showed before. Only the tab that asked for it writes the tags on the chart,
 * once, from what its chart shows, never from the entry: an entry that names
 * an asker writes nothing by itself.
 *
 * useVega and useSelectionTags are real here; vega and vega-lite are the
 * mocks of vegaSelectionTagRestore.test.tsx, whose vega-lite gives each select
 * the signals vega-lite 6 compiles it into, a click's tuple among them.
 */
import React from "react";
import { act, render, renderHook } from "@testing-library/react";
import { VisInteractionType } from "../../constants";

jest.mock("vega", () => {
  const views: any[] = [];
  const changeset = () => {
    const cs: any = { remove: () => cs, insert: () => cs, modify: () => cs };
    return cs;
  };
  // A select's signal as vega-lite resolves it from its store.
  const resolved = (tuples: any[]) => {
    if (tuples.length === 0) return {};
    if (!tuples[0].fields) {
      return {
        _vgsid_: new Set(tuples.map((tuple) => tuple._vgsid_)),
        vlPoint: { or: tuples.map((tuple) => ({ _vgsid_: tuple._vgsid_ })) },
      };
    }
    const fields: string[] = tuples[0].fields.map((field: any) => field.field);
    const points = tuples.map((tuple) => Object.fromEntries(fields.map((field, i) => [field, tuple.values[i]])));
    return { ...Object.fromEntries(fields.map((field) => [field, points.map((point) => point[field])])), vlPoint: { or: points } };
  };
  class View {
    /** The `_vgsid_` a view gives rows 0, 1 and 2 of the chart's input. */
    static ids: number[] = [11, 12, 13];
    spec: any;
    ids: number[];
    signals: Record<string, any> = { width: 300 };
    data: Record<string, any[]> = {};
    restored: any[] = [];
    listeners: Record<string, (name: string, value: any) => void> = {};
    heard: Record<string, any> = {};
    constructor(spec: any) {
      this.spec = spec;
      this.ids = View.ids;
      for (const signal of spec.signals ?? []) {
        if (!signal.name.includes("_tuple")) this.signals[signal.name] = {};
      }
      views.push(this);
    }
    logLevel() { return this; }
    renderer() { return this; }
    initialize() { return this; }
    tooltip() { return this; }
    hover() { return this; }
    addEventListener() { return this; }
    width() { return this; }
    height() { return this; }
    resize() { return this; }
    // A listener hears its signal after each run that changed it, the first included.
    finalize() { return this; }
    runAsync() {
      return Promise.resolve().then(() => {
        for (const [name, listener] of Object.entries(this.listeners)) {
          if (name in this.heard && this.heard[name] === this.signals[name]) continue;
          this.heard[name] = this.signals[name];
          listener(name, this.signals[name]);
        }
        return this;
      });
    }
    signal(name: string) { return this.signals[name]; }
    scenegraph() {
      return {
        root: { marktype: "symbol", items: this.ids.map((id, row) => ({ datum: { _vgsid_: id, __row_index__: row } })) },
      };
    }
    getState(options?: any) {
      const keep = (all: Record<string, any>, test: any) =>
        Object.fromEntries(Object.entries(all).filter(([name, value]) => !options || (!!test && test(name, value))));
      return { signals: keep(this.signals, options?.signals), data: keep(this.data, options?.data) };
    }
    setState(state: any) {
      this.restored.push(state);
      this.signals = { ...this.signals, ...state.signals };
      this.data = { ...this.data, ...state.data };
      for (const [name, tuples] of Object.entries(state.data ?? {})) {
        if (name.endsWith("_store")) this.signals[name.slice(0, -"_store".length)] = resolved(tuples as any[]);
      }
      return this;
    }
    /** A click on the marks of *datums* (rows of the chart's input): each
     * one's tuple, as the update of `<select>_tuple` builds it, in the store. */
    click(select: string, datums: any[]) {
      const fields = (this.spec.signals ?? []).find((signal: any) => signal.name === `${select}_tuple_fields`)?.value;
      const tuples = datums.map((datum) => (fields
        ? { unit: "", fields, values: fields.map((field: any) => datum[field.field]) }
        : { unit: "", _vgsid_: this.ids[datum.__row_index__] }));
      this.data[`${select}_store`] = tuples;
      this.signals[select] = resolved(tuples);
      return this.runAsync();
    }
    addSignalListener(name: string, listener: any) {
      if (!(name in this.signals)) throw new Error(`Unrecognized signal name: "${name}"`);
      this.listeners[name] = listener;
    }
    change(name: string) {
      const { datasetsRead, unrecognizedDataset } = require("../_support/vegaViewDatasets");
      if (!datasetsRead(this.spec).has(name)) throw unrecognizedDataset(name);
      return this;
    }
  }
  // The dashboard page's views take a loader that reads only saved data (useVega's offlineViewOptionsOnce).
  return { changeset, View, loader: (options: any) => options, parse: (spec: any) => spec, Warn: 2, __views: views };
}, { virtual: true });

jest.mock("vega-lite", () => {
  const clicked = "datum && item().mark.marktype !== 'group' && indexof(item().mark.role, 'legend') < 0 ? ";
  const signalsOf = (param: any) => {
    const select = typeof param.select === "string" ? { type: param.select } : param.select;
    const name = param.name;
    if (select.type === "interval") return [{ name }, { name: `${name}_x` }];
    if (!select.fields) {
      return [
        { name },
        { name: `${name}_tuple`, on: [{ update: `${clicked}{unit: "", _vgsid_: (item().isVoronoi ? datum.datum : datum)["_vgsid_"]} : null` }] },
      ];
    }
    return [
      { name },
      {
        name: `${name}_tuple`,
        on: [{ update: `${clicked}{unit: "", fields: ${name}_tuple_fields, values: [(item().isVoronoi ? datum.datum : datum)["${select.fields[0]}"]]} : null` }],
      },
      { name: `${name}_tuple_fields`, value: select.fields.map((field: string) => ({ type: "E", field })) },
    ];
  };
  return {
    compile: (spec: any) => ({
      spec: { ...spec, signals: (spec.params ?? []).filter((param: any) => param.select).flatMap(signalsOf) },
    }),
  };
}, { virtual: true });

let mockFlow: Record<string, unknown> = {};
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => mockFlow }));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../services/api", () => ({ fetchData: jest.fn(), fetchPreviewData: jest.fn() }));

import { useVega } from "../../hook/useVega";
import { useSelectionTags } from "../../providers/flow/useSelectionTags";
import { resetViewSelections } from "../../utils/references/viewSelections";
import {
  AGENT_CHANGE,
  NODE_VIEW,
  agentSelectionAwaited,
  agentSelectionStatus,
  resetAgentSelections,
  showAgentSelection,
} from "../../utils/references/agentSelections";
import { DRAWN_AGAIN, type SelectionTag } from "../../utils/references/selectionTags";

const vegaMock = () => jest.requireMock("vega") as any;
const views = (): any[] => vegaMock().__views;
const lastView = () => views()[views().length - 1];

/** Three units, by `osm_id`. */
const UNITS = {
  dataType: "dataframe",
  data: { osm_id: [1001, 1002, 1003], label: ["Alice", "Bob", "Charlie"], value: [30, 10, 50] },
};
const chartWith = (params: any[]) =>
  JSON.stringify({
    params,
    mark: { type: "point", filled: true },
    encoding: { x: { field: "value", type: "quantitative" } },
  });
const PICK = chartWith([{ name: "pick", select: "point" }]);
const PICK_BY_ID = chartWith([{ name: "pick", select: { type: "point", fields: ["osm_id"] } }]);

/** The View Analyst's selection of *values*, asked for by Ana. */
const entry = (values: number[], changeId = "change-1") => ({
  field: "osm_id", values, agent: "View Analyst", coord: "agent.curio.view-analyst@1",
  attachmentId: "att-1", changeId, asker: { account: "7", name: "Ana" }, at: "2026-12-19T20:15:00Z",
});
const shared = (values: number[], changeId?: string) => ({ [NODE_VIEW]: entry(values, changeId) });

/** The store clicks on the rows holding *ids* set, as the chart's `pick_tuple` builds each tuple. */
const clickedStore = (ids: number[]) => ids.map((id) => ({ unit: "", fields: [{ type: "E", field: "osm_id" }], values: [id] }));
/** Row *index* of the chart's input, as its mark's datum holds it. */
const row = (index: number) => ({
  __row_index__: index, osm_id: UNITS.data.osm_id[index], label: UNITS.data.label[index], value: UNITS.data.value[index],
});

const mockClear = jest.fn();
const settle = async () => {
  await act(async () => {});
  await act(async () => {});
};

/** The chart *spec* drawn with the dataflow's entries *selections*, on the canvas or the dashboard. */
async function drawn(spec: string, selections: unknown, { dashboard = false } = {}) {
  mockFlow = { workflowNameRef: { current: "wf" }, dashboardOn: dashboard, nodes: [], clearSelectionTagsOf: mockClear };
  const interactionsCallback = jest.fn();
  const base = { nodeId: "chart", input: UNITS, interactionsCallback, outputCallback: jest.fn() };
  const hook = renderHook(
    ({ sharedSelections }: { sharedSelections: unknown }) => useVega({ data: { ...base, sharedSelections }, code: spec }),
    { initialProps: { sharedSelections: selections } },
  );
  await act(async () => {
    await hook.result.current.handleCompileGrammar(spec);
  });
  await settle();
  const bring = async (next: unknown) => {
    hook.rerender({ sharedSelections: next });
    await settle();
  };
  return { hook, view: lastView(), interactionsCallback, bring };
}

/** Every `pick` the chart told the flow. */
const picksSent = (interactionsCallback: jest.Mock) =>
  interactionsCallback.mock.calls.map(([interactions]) => interactions?.pick).filter(Boolean);
const storeOf = (view: any) => view.data.pick_store;

beforeAll(() => {
  (globalThis as any).ResizeObserver ??= class { observe() {} disconnect() {} };
});

beforeEach(() => {
  document.body.innerHTML = '<div id="vegachart"></div>';
  views().length = 0;
  vegaMock().View.ids = [11, 12, 13];
  mockClear.mockClear();
  resetViewSelections();
  resetAgentSelections();
});

describe("an agent's selection in a chart", () => {
  test("draws as the chart's own: the store clicks on its rows set, told to the flow as the agent's", async () => {
    const { view, interactionsCallback } = await drawn(PICK_BY_ID, shared([1003, 1001]));

    // Alice and Charlie, rows 0 and 2: what clicks on them put in the store.
    const { view: clickedView } = await drawn(PICK_BY_ID, undefined);
    await act(async () => {
      await clickedView.click("pick", [row(0), row(2)]);
    });
    expect(storeOf(view)).toEqual(storeOf(clickedView));
    expect(storeOf(view)).toEqual(clickedStore([1001, 1003]));
    expect(view.signal("pick")).toEqual(clickedView.signal("pick"));

    // Told once it is in, marked, and never the empty selection the view starts on.
    const marked = picksSent(interactionsCallback).filter((pick: any) => pick.priority === 1);
    expect(marked.length).toBeGreaterThan(0);
    for (const pick of marked) {
      expect(pick).toEqual(expect.objectContaining({
        type: VisInteractionType.POINT, data: [{ osm_id: 1001 }, { osm_id: 1003 }], [AGENT_CHANGE]: "change-1",
      }));
    }
    expect(agentSelectionStatus("chart", NODE_VIEW)).toEqual({ changeId: "change-1", state: "shown", here: 2, kind: "chart" });
    expect(mockClear).not.toHaveBeenCalled();
  });

  test("that the dataflow brings after the chart drew goes into the view as it stands", async () => {
    const { view, interactionsCallback, bring } = await drawn(PICK_BY_ID, undefined);
    expect(view.restored).toEqual([]);

    await bring(shared([1002]));

    expect(views()).toHaveLength(1);
    expect(view.restored.at(-1)).toEqual({ data: { pick_store: clickedStore([1002]) } });
    expect(picksSent(interactionsCallback).at(-1)).toEqual(
      expect.objectContaining({ data: [{ osm_id: 1002 }], priority: 1, [AGENT_CHANGE]: "change-1" }),
    );
  });

  test("counts here the values this chart's rows hold", async () => {
    // 9999 is no row of this tab's chart.
    await drawn(PICK_BY_ID, shared([1003, 9999]));
    expect(agentSelectionStatus("chart", NODE_VIEW)).toEqual(expect.objectContaining({ state: "shown", here: 1 }));
  });

  test("taken off, the chart goes back to the selection it showed before", async () => {
    const { view, interactionsCallback, bring } = await drawn(PICK_BY_ID, undefined);
    await act(async () => {
      await view.click("pick", [row(1)]);
    });
    expect(picksSent(interactionsCallback).at(-1)).toEqual(expect.objectContaining({ data: [{ osm_id: 1002 }] }));

    await bring(shared([1003]));
    expect(storeOf(view)).toEqual(clickedStore([1003]));
    // Another change of the agent's replaces it, and the chart still goes back to Bob.
    await bring(shared([1001], "change-2"));
    expect(storeOf(view)).toEqual(clickedStore([1001]));

    await bring(undefined);
    expect(storeOf(view)).toEqual(clickedStore([1002]));
    expect(picksSent(interactionsCallback).at(-1)).toEqual(
      expect.objectContaining({ data: [{ osm_id: 1002 }], priority: 1, [AGENT_CHANGE]: null }),
    );
    expect(agentSelectionStatus("chart", NODE_VIEW)).toBeUndefined();
  });

  test("a person's click takes its place in this tab alone, and Show puts it back", async () => {
    const { view, interactionsCallback } = await drawn(PICK_BY_ID, shared([1003]));

    await act(async () => {
      await view.click("pick", [row(0)]);
    });
    const clicked = picksSent(interactionsCallback).at(-1);
    expect(clicked).toEqual(expect.objectContaining({ data: [{ osm_id: 1001 }], priority: 1 }));
    expect(clicked[AGENT_CHANGE]).toBeUndefined();
    expect(agentSelectionStatus("chart", NODE_VIEW)).toEqual({ changeId: "change-1", state: "dismissed", here: 1, kind: "chart" });

    await act(async () => {
      showAgentSelection("chart", NODE_VIEW);
    });
    await settle();
    expect(storeOf(view)).toEqual(clickedStore([1003]));
    expect(picksSent(interactionsCallback).at(-1)).toEqual(
      expect.objectContaining({ data: [{ osm_id: 1003 }], [AGENT_CHANGE]: "change-1" }),
    );
    expect(agentSelectionStatus("chart", NODE_VIEW)).toEqual(expect.objectContaining({ state: "shown" }));
  });

  test("brought back by Show, then taken off: the chart goes back to the click Show replaced", async () => {
    const { view, interactionsCallback, bring } = await drawn(PICK_BY_ID, shared([1003]));
    await act(async () => {
      await view.click("pick", [row(0)]);
    });
    await act(async () => {
      showAgentSelection("chart", NODE_VIEW);
    });
    await settle();
    expect(storeOf(view)).toEqual(clickedStore([1003]));

    await bring(undefined);
    expect(storeOf(view)).toEqual(clickedStore([1001]));
    expect(picksSent(interactionsCallback).at(-1)).toEqual(
      expect.objectContaining({ data: [{ osm_id: 1001 }], priority: 1, [AGENT_CHANGE]: null }),
    );
    expect(agentSelectionStatus("chart", NODE_VIEW)).toBeUndefined();
  });

  test("goes back in each view the chart draws again, told then as the draw's", async () => {
    const { hook, interactionsCallback } = await drawn(PICK_BY_ID, shared([1003]));
    // The first draw puts in a selection this tab had not shown: a new one.
    expect(picksSent(interactionsCallback).at(-1)).toEqual(expect.objectContaining({ [AGENT_CHANGE]: "change-1" }));
    expect(picksSent(interactionsCallback).at(-1)).not.toHaveProperty(DRAWN_AGAIN);
    await act(async () => {
      await hook.result.current.handleCompileGrammar(PICK_BY_ID);
    });
    await settle();
    expect(views()).toHaveLength(2);
    expect(lastView().restored).toEqual([{ data: { pick_store: clickedStore([1003]) } }]);
    // A linked view keeps a newer click of another view (interactionRoutes `staysNewest`).
    expect(picksSent(interactionsCallback).at(-1)).toEqual(
      expect.objectContaining({ data: [{ osm_id: 1003 }], priority: 1, [AGENT_CHANGE]: "change-1", [DRAWN_AGAIN]: true }),
    );
  });

  test("a chart with no point select over the entry's field shows none, and says the field is gone", async () => {
    // The chart's select picks rows by their place, not by osm_id.
    const { view } = await drawn(PICK, shared([1003]));
    expect(view.restored).toEqual([]);
    expect(agentSelectionStatus("chart", NODE_VIEW)).toEqual({ changeId: "change-1", state: "gone", here: null, kind: "chart" });
  });

  test("the dashboard page shows none", async () => {
    const { view, interactionsCallback } = await drawn(PICK_BY_ID, shared([1003]), { dashboard: true });
    expect(view.restored).toEqual([]);
    expect(picksSent(interactionsCallback).some((pick: any) => AGENT_CHANGE in pick)).toBe(false);
    expect(agentSelectionStatus("chart", NODE_VIEW)).toBeUndefined();
  });
});

describe("the tags on a chart that shows an agent's selection", () => {
  // useSelectionTags over the nodes below, fed what the chart tells it as the
  // flow feeds it.
  let nodes: any[] = [];
  const stale = jest.fn();
  const dirty = jest.fn();
  const setNodes = jest.fn((update: any) => {
    nodes = typeof update === "function" ? update(nodes) : update;
  });
  let chart: ReturnType<typeof useVega> | null = null;
  let tags: ReturnType<typeof useSelectionTags> | null = null;

  const tagHolding = (ids: SelectionTag["ids"]): SelectionTag => ({ name: "picked", node: "chart", column: "osm_id", ids });
  const withEntry = (selections: unknown) => {
    nodes = nodes.map((node) => (node.id === "chart" ? { ...node, data: { ...node.data, sharedSelections: selections } } : node));
  };

  function Flow({ spec, selections }: { spec: string; selections: unknown }) {
    const [interactions, setInteractions] = React.useState<any[]>([]);
    tags = useSelectionTags({
      interactions,
      reactFlow: { getNodes: () => nodes } as any,
      setNodes: setNodes as any,
      markNodeStaleRef: { current: stale },
      markDirtyRef: { current: dirty },
    });
    mockFlow = { workflowNameRef: { current: "wf" }, dashboardOn: false, nodes, clearSelectionTagsOf: tags.clearViewTags };
    const data = React.useMemo(
      () => ({
        nodeId: "chart",
        input: UNITS,
        sharedSelections: selections,
        outputCallback: jest.fn(),
        interactionsCallback: (details: any, nodeId: string) => setInteractions([{ nodeId, details, priority: 1 }]),
      }),
      [selections],
    );
    chart = useVega({ data, code: spec });
    return null;
  }

  async function drawnInFlow(selections: unknown) {
    nodes = [
      { id: "chart", data: { nodeId: "chart", sharedSelections: selections } },
      { id: "counter", data: { nodeId: "counter", selections: [tagHolding([1001])] } },
    ];
    const page = render(<Flow spec={PICK_BY_ID} selections={selections} />);
    await act(async () => {
      await chart!.handleCompileGrammar(PICK_BY_ID);
    });
    await settle();
    return page;
  }

  const counterTag = () => nodes.find((node) => node.id === "counter").data.selections[0];
  const wait = (ms: number) => act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
  });

  beforeEach(() => {
    stale.mockClear();
    dirty.mockClear();
    setNodes.mockClear();
  });

  test("an entry that names Ana as its asker makes no tab write them", async () => {
    // As a tab that did not ask sees it, or as a forged entry would read.
    await drawnInFlow(shared([1003]));
    expect(storeOf(lastView())).toEqual(clickedStore([1003]));
    expect(counterTag().ids).toEqual([1001]);
    expect(setNodes).not.toHaveBeenCalled();
    expect(stale).not.toHaveBeenCalled();
  });

  test("drawn again, the chart puts the agent's selection back and leaves them as they are", async () => {
    // The tag holds 1001, which the chart would put back were there no entry.
    await drawnInFlow(shared([1003]));
    await act(async () => {
      await chart!.handleCompileGrammar(PICK_BY_ID);
    });
    await settle();
    expect(views()).toHaveLength(2);
    expect(storeOf(lastView())).toEqual(clickedStore([1003]));
    expect(counterTag().ids).toEqual([1001]);
    expect(setNodes).not.toHaveBeenCalled();
    expect(stale).not.toHaveBeenCalled();
  });

  test("a person's click writes them, as a click does, and Show writes none", async () => {
    await drawnInFlow(shared([1003]));
    await act(async () => {
      await lastView().click("pick", [row(1)]);
    });
    await settle();
    expect(counterTag().ids).toEqual([1002]);
    expect(stale).toHaveBeenCalledTimes(1);
    setNodes.mockClear();
    stale.mockClear();

    await act(async () => {
      showAgentSelection("chart", NODE_VIEW);
    });
    await settle();
    await wait(150);
    expect(storeOf(lastView())).toEqual(clickedStore([1003]));
    expect(counterTag().ids).toEqual([1002]);
    expect(setNodes).not.toHaveBeenCalled();
    expect(stale).not.toHaveBeenCalled();
  });

  test("the tab that asked writes them once, from what its chart shows", async () => {
    await drawnInFlow(shared([1003]));
    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-1");
    });
    await settle();
    expect(counterTag().ids).toEqual([1003]);
    expect(stale).toHaveBeenCalledTimes(1);
    expect(stale).toHaveBeenCalledWith("counter");
  });

  test("asked before the dataflow's doc brings the entry: written once the chart shows it", async () => {
    const page = await drawnInFlow(undefined);
    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-1");
    });
    await wait(150);
    expect(setNodes).not.toHaveBeenCalled();
    // The tag holds an older selection until then, which no view drawn meanwhile takes for a newer one.
    expect(agentSelectionAwaited("chart", NODE_VIEW, "change-1")).toBe(true);

    withEntry(shared([1002]));
    page.rerender(<Flow spec={PICK_BY_ID} selections={nodes[0].data.sharedSelections} />);
    await settle();
    await wait(250);
    await settle();
    expect(agentSelectionAwaited("chart", NODE_VIEW, "change-1")).toBe(false);
    expect(counterTag().ids).toEqual([1002]);
    expect(stale).toHaveBeenCalledTimes(1);
  });

  test("its Undo: written once the chart went back to what it showed before", async () => {
    const page = await drawnInFlow(undefined);
    await act(async () => {
      await lastView().click("pick", [row(1)]);
    });
    await settle();
    // Bob's own click wrote them, as a click does.
    expect(counterTag().ids).toEqual([1002]);

    withEntry(shared([1003]));
    page.rerender(<Flow spec={PICK_BY_ID} selections={nodes[0].data.sharedSelections} />);
    await settle();
    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-1");
    });
    await settle();
    expect(counterTag().ids).toEqual([1003]);
    stale.mockClear();

    // Pressed before the doc takes the entry away: nothing yet.
    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-1", true);
    });
    await wait(150);
    expect(counterTag().ids).toEqual([1003]);

    withEntry({});
    page.rerender(<Flow spec={PICK_BY_ID} selections={{}} />);
    await settle();
    await wait(250);
    await settle();
    expect(storeOf(lastView())).toEqual(clickedStore([1002]));
    expect(counterTag().ids).toEqual([1002]);
    expect(stale).toHaveBeenCalledTimes(1);
  });

  test("its Undo pressed once the doc took the entry away: written at once", async () => {
    const page = await drawnInFlow(shared([1003]));
    withEntry({});
    page.rerender(<Flow spec={PICK_BY_ID} selections={{}} />);
    await settle();
    expect(storeOf(lastView())).toEqual([]);
    // Taken off, as every tab takes it off: no tab writes them for that.
    expect(setNodes).not.toHaveBeenCalled();

    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-1", true);
    });
    await settle();
    expect(counterTag().ids).toEqual([]);
    expect(stale).toHaveBeenCalledTimes(1);
  });

  test("the Undo of the agent's own clear: written once the chart shows the selection it brings back", async () => {
    const page = await drawnInFlow(shared([1003]));
    // The agent's clear, a change whose id no entry holds, asked here.
    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-2");
    });
    withEntry({});
    page.rerender(<Flow spec={PICK_BY_ID} selections={{}} />);
    await settle();
    await wait(250);
    await settle();
    expect(counterTag().ids).toEqual([]);
    expect(stale).toHaveBeenCalledTimes(1);
    stale.mockClear();

    // Its Undo, pressed before the doc brings the selection back: nothing yet.
    await act(async () => {
      tags!.writeAgentSelectionTags!("chart", NODE_VIEW, "change-2", true);
    });
    await wait(150);
    expect(stale).not.toHaveBeenCalled();

    withEntry(shared([1003]));
    page.rerender(<Flow spec={PICK_BY_ID} selections={nodes[0].data.sharedSelections} />);
    await settle();
    await wait(250);
    await settle();
    expect(storeOf(lastView())).toEqual(clickedStore([1003]));
    expect(counterTag().ids).toEqual([1003]);
    expect(stale).toHaveBeenCalledTimes(1);
  });

  test("Clear takes the entry out of the node's data alone, and the chart goes back", async () => {
    const two = { ...shared([1003]), "map-1": { ...entry([5], "change-9"), field: "osm_id" } };
    const page = await drawnInFlow(two);
    await act(async () => {
      tags!.clearAgentSelection!("chart", NODE_VIEW);
    });
    const chartNode = nodes.find((node) => node.id === "chart");
    expect(chartNode.data.sharedSelections).toEqual({ "map-1": two["map-1"] });
    expect(dirty).toHaveBeenCalled();

    page.rerender(<Flow spec={PICK_BY_ID} selections={chartNode.data.sharedSelections} />);
    await settle();
    await wait(250);
    await settle();
    expect(storeOf(lastView())).toEqual([]);
    // Written once, from what the chart went back to: nothing.
    expect(counterTag().ids).toEqual([]);
    expect(stale).toHaveBeenCalledTimes(1);
  });
});
