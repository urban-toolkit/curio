/**
 * The canvas and the dataflow's Yjs doc kept in step both ways
 * (`providers/flow/useDataflowDoc.ts`), on the REAL FlowProvider and its real
 * load (`useCode().loadTrill`), bound to a doc as the server's first sync
 * leaves one.
 *
 * Each field `TrillGenerator.generateTrill` writes goes both ways: a change
 * another tab makes to it in the doc reaches this canvas, where
 * `generateTrill` writes it back as the doc holds it; and a change made on
 * this canvas reaches the doc. The fields come from `generateTrill` itself,
 * for a node with every setting set, so a field added to it later fails here
 * until it goes both ways.
 */
import React from "react";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react";
import { ReactFlow, ReactFlowProvider, type Connection } from "reactflow";
import * as Y from "yjs";
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";

class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
    (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

const mockShowToast = jest.fn();
jest.mock("../../providers/ToastProvider", () => ({
    useToastContext: () => ({ showToast: mockShowToast }),
    useOptionalToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../hook/useVega", () => ({
    useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });
// The history routes a tab's drawer calls: the versions it lists, and what
// putting one back answers.
const mockVersions = jest.fn();
const mockPutBack = jest.fn();
jest.mock("../../api/historyApi", () => {
    const actual = jest.requireActual("../../api/historyApi");
    return {
        ...actual,
        historyApi: {
            ...actual.historyApi,
            versions: (...args: unknown[]) => mockVersions(...args),
            putBack: (...args: unknown[]) => mockPutBack(...args),
        },
    };
});

import FlowProvider, { useFlowContext } from "../../providers/FlowProvider";
import { useCode } from "../../hook/useCode";
import { CANVAS_ORIGIN, DataflowDocContext, type DocBinding } from "../../providers/collab/docContext";
import { DataflowDocProvider } from "../../providers/collab/docProvider";
import { applyDataflow, dataflowToDoc, docToDataflow } from "../../providers/collab/docMapping";
import { remoteDrags } from "../../providers/collab/presence";
import { buildCodeNode, nodeMetaFromTrill } from "../../hook/codeNodes";
import { METADATA_FIELD_DATA, NODE_FIELD_DATA, trillNodeOf } from "../../providers/flow/useDataflowDoc";
import { setCurrentProject } from "../../registry/projectPackagesStore";
import { TrillGenerator } from "../../TrillGenerator";
import { ConnectionValidator } from "../../ConnectionValidator";
import { serverHistory } from "../../providers/history/serverHistory";
import { DataflowProvenance } from "../../components/provenance/DataflowProvenance";
import { AGENT_DOCK_REFRESH_EVENT } from "../../services/agents/agentEvents";

const PROJECT = "7c3e0f42-5b9a-4d0e-9c1f-2a8b6d4e1f30";
const TYPE = "curio.builtin/python-computation@1";

/** Each node field's value in another tab's change, and a second one. */
const NODE_SAMPLES: Record<string, [unknown, unknown]> = {
    type: ["curio.builtin/js-computation@1", TYPE],
    x: [111, 222],
    y: [333, 444],
    width: [640, 700],
    height: [480, 500],
    minimized: [true, false],
    minimizedWidth: [300, 320],
    minimizedHeight: [80, 96],
    dashboardPinned: [true, false],
    dashboardX: [5, 6],
    dashboardY: [7, 8],
    dashboardWidth: [300, 320],
    dashboardHeight: [200, 220],
    saveOutputDataset: [true, false],
    content: ["x = 42\n", "x = 43\n"],
    out: ["DATAFRAME", "GEODATAFRAME"],
    in: ["GEODATAFRAME", "DATAFRAME"],
    goal: ["Compute the heat", "Map the heat"],
    title: ["Renamed", "Renamed again"],
};

/** Fields a save writes only beside their partner: the dashboard's place and
 *  size (`generateTrill`, and a load reads them so). A change to one comes
 *  with the other. */
const PARTNERS: Record<string, string> = {
    dashboardX: "dashboardY",
    dashboardY: "dashboardX",
    dashboardWidth: "dashboardHeight",
    dashboardHeight: "dashboardWidth",
};

/** Flags a save writes only when they are on. */
const ONLY_WHEN_ON = new Set(["minimized", "dashboardPinned"]);

/** What a save writes for *field* set to *value*. */
const asSaved = (field: string, value: unknown) => (ONLY_WHEN_ON.has(field) && value === false ? undefined : value);

/** The same for each `metadata` setting. */
const METADATA_SAMPLES: Record<string, [unknown, unknown]> = {
    keywords: [[3, 4], [5]],
    datasetRefs: [["data.utk.parks@1"], ["data.utk.trees@1"]],
    datasetSource: [{ datasetId: "data.utk.parks@1", title: "Parks" }, { datasetId: "data.utk.trees@1", title: "Trees" }],
    datasetWidgets: [
        { data: { id: "data.utk.parks@1", title: "Parks", format: "csv", refs: ["data.utk.parks@1"] } },
        { data: { id: "data.utk.trees@1", title: "Trees", format: "csv", refs: ["data.utk.trees@1"] } },
    ],
    modelRefs: [[{ id: "model.utk.trees@1", name: "Trees" }], [{ id: "model.utk.roofs@1", name: "Roofs" }]],
    appearance: [{ backgroundColor: "#ffefb0" }, { backgroundColor: "#c8e6c9" }],
    simpleVis: [{ imageColumn: "image" }, { imageColumn: "photo" }],
    packageTemplateConfig: [{ description: "configured" }, { description: "configured again" }],
    dataPool: [{ insideChart: "MERGE_AND" }, { betweenCharts: "MERGE_OR" }],
    widgets: [
        [{ name: "rows", type: "number", default: 5, value: 9 }],
        [{ name: "rows", type: "number", default: 5, value: 12 }],
    ],
    copiedFrom: [["origin"], ["origin", "copy"]],
    selections: [
        [{ name: "picked", node: "m", column: "id", ids: [1, 2] }],
        [{ name: "picked", node: "m", column: "id", ids: [3] }],
    ],
    sharedSelections: [
        { "*": { field: "id", values: [1, 2], agent: "View Analyst" } },
        { "*": { field: "id", values: [3], agent: "View Analyst" }, roofs: { field: "id", values: ["r1"] } },
    ],
};

function spec() {
    return {
        dataflow: {
            name: "Bound", task: "", timestamp: 1, provenance_id: "Bound", packages: ["curio.builtin@1"],
            nodes: [
                { id: "n", type: TYPE, x: 0, y: 0, content: "x = 1\n", out: "DEFAULT", in: "DEFAULT", goal: "",
                  saveOutputDataset: false },
                { id: "m", type: TYPE, x: 600, y: 0, content: "y = 1\n", out: "DEFAULT", in: "DEFAULT", goal: "",
                  saveOutputDataset: false },
            ],
            edges: [{ id: "n-m", source: "n", target: "m", sourceHandle: "out", targetHandle: "in" }],
        },
    };
}

type FlowApi = ReturnType<typeof useFlowContext>;
let api: FlowApi;
let code: ReturnType<typeof useCode>;
let provider: DataflowDocProvider;

const Bridge: React.FC = () => {
    api = useFlowContext();
    code = useCode();
    return (
        <div style={{ width: 800, height: 600 }}>
            <ReactFlow nodes={api.nodes} edges={api.edges} onNodesChange={api.onNodesChange} onEdgesChange={api.onEdgesChange} />
        </div>
    );
};

async function flush() {
    await act(async () => {
        await Promise.resolve();
    });
}

/** The doc another tab and the server hold, as the first sync leaves it. */
function serverDoc(dataflow: any, canWrite = true): DataflowDocProvider {
    const held = new DataflowDocProvider(PROJECT, { canWrite });
    dataflowToDoc(dataflow, held.doc, "doc-1");
    held.synced = true;
    return held;
}

/** Open the dataflow on a canvas bound to *held*; *docChange* is what
 *  another tab changed in the doc since the file was read. */
async function open(held: DataflowDocProvider, loaded = spec()) {
    provider = held;
    setCurrentProject(PROJECT, []);
    const binding: DocBinding = { provider: held, synced: true };
    render(
        <DataflowDocContext.Provider value={binding}>
            <ReactFlowProvider>
                <FlowProvider>
                    <Bridge />
                </FlowProvider>
            </ReactFlowProvider>
        </DataflowDocContext.Provider>,
    );
    await flush();
    act(() => {
        code.loadTrill(loaded);
    });
    await flush();
    await flush();
}

/** Another tab's change, from the doc's *before* to *after*, as the
 *  provider applies one the server relays. */
async function fromAnotherTab(change: (dataflow: any) => void) {
    const before = docToDataflow(provider.doc);
    const after = JSON.parse(JSON.stringify(before));
    change(after);
    await act(async () => {
        provider.doc.transact(() => applyDataflow(provider.doc, before, after), provider);
    });
    await flush();
}

/** This canvas connects *source*'s output to *target*'s input, as a person's
 *  drag does. The type check reads the node descriptors, which this harness
 *  registers none of (`setCurrentProject(PROJECT, [])`), so for this one
 *  connection it is told the two types match, as the loaded registry says. */
function connect(source: string, target: string) {
    const compatible = jest.spyOn(ConnectionValidator, "checkBoxCompatibility").mockReturnValue(true);
    try {
        act(() => api.onConnect({ source, target, sourceHandle: "out", targetHandle: "in" } as Connection));
    } finally {
        compatible.mockRestore();
    }
}

/** The room's socket of a tab that comes back: what the tab sends of the
 *  doc's protocol is kept, and the server's sync messages reach the provider
 *  as socket.io hands them over. */
class RoomSocket {
    connected = true;
    sent: Array<{ message: Uint8Array; ack?: (answer: any) => void }> = [];
    private handlers: Record<string, Array<(payload: any) => void>> = {};

    on(event: string, handler: (payload: any) => void) {
        (this.handlers[event] ??= []).push(handler);
    }

    off(event: string, handler: (payload: any) => void) {
        this.handlers[event] = (this.handlers[event] ?? []).filter((h) => h !== handler);
    }

    emit(event: string, payload: any, ack?: (answer: any) => void) {
        if (event === "yjs") this.sent.push({ message: payload.message, ack });
    }

    /** The server sends the sync message *write* frames. */
    receive(write: (encoder: encoding.Encoder) => void) {
        const encoder = encoding.createEncoder();
        encoding.writeVarUint(encoder, 0);
        write(encoder);
        const message = encoding.toUint8Array(encoder);
        for (const handler of this.handlers.yjs ?? []) handler({ projectId: PROJECT, message: message.slice().buffer });
    }
}

const docNode = (id = "n") => docToDataflow(provider.doc).nodes.find((n: any) => n.id === id);
const canvasNode = (id = "n") => api.nodes.find((n: any) => n.id === id) as any;

/** What a load builds on the canvas for *node*'s Trill: the data its fields
 *  become there, so a change made on the canvas is made as a load holds it. */
function canvasDataFor(trillNode: any, keys: readonly string[]): Record<string, unknown> {
    const built = buildCodeNode(trillNode.type, nodeMetaFromTrill(trillNode, () => ({ x: 0, y: 0 })), {
        pythonInterpreter: {}, jsInterpreter: {}, outputCallback: null, interactionsCallback: null,
        propagationCallback: null, defaultSaveOutputDataset: false, position: () => ({ x: 0, y: 0 }),
    });
    return Object.fromEntries(keys.filter((k) => k !== "position").map((key) => [key, (built.data as any)[key]]));
}

afterEach(() => {
    provider?.destroy();
    mockShowToast.mockClear();
});

describe("the fields the cases cover are those generateTrill writes", () => {
    test("every node field and every metadata setting", () => {
        const full: any = {
            id: "full", position: { x: 1, y: 2 },
            data: {
                nodeId: "full", nodeType: TYPE, nodeWidth: 1, nodeHeight: 1, minimized: true,
                minimizedWidth: 1, minimizedHeight: 1, dashboardPinned: true,
                dashboardX: 1, dashboardY: 1, dashboardWidth: 1, dashboardHeight: 1, saveOutputDataset: true,
                code: "c", out: "o", in: "i", goal: "g", title: "t",
                keywords: [1], datasetRefs: ["d"], datasetSource: { datasetId: "d" },
                datasetWidgets: { w: { id: "d", title: "d", format: "csv", refs: ["d"] } },
                modelRefs: [{ id: "m", name: "m" }], appearance: { backgroundColor: "#fff" },
                simpleVis: { imageColumn: "i" },
                packageTemplateConfig: { description: "d" },
                dataPool: { insideChart: "MERGE_AND" }, widgets: [{ name: "w", type: "number", default: 1 }],
                copiedFrom: ["c"], selections: [{ name: "s", node: "n", column: "c", ids: [1] }],
                sharedSelections: { "*": { field: "c", values: [1] } },
            },
        };
        const trill = TrillGenerator.generateTrill([full], [], "f").dataflow.nodes[0];
        const nodeFields = Object.keys(trill).filter((f) => f !== "id" && f !== "metadata").sort();
        expect(Object.keys(NODE_SAMPLES).sort()).toEqual(nodeFields);
        expect(Object.keys(METADATA_SAMPLES).sort()).toEqual(Object.keys(trill.metadata).sort());
        // And the canvas data each becomes is named for the doc's changes.
        expect(Object.keys(NODE_FIELD_DATA).filter((f) => f !== "warnings").sort()).toEqual(nodeFields);
        expect(Object.keys(METADATA_FIELD_DATA).sort()).toEqual(Object.keys(trill.metadata).sort());
    });
});

describe("another tab's change to a node's field reaches this canvas", () => {
    test.each(Object.keys(NODE_SAMPLES).filter((f) => f !== "type"))("%s", async (field) => {
        await open(serverDoc(spec().dataflow));
        const [value] = NODE_SAMPLES[field];
        await fromAnotherTab((df) => {
            df.nodes[0][field] = value;
            const partner = PARTNERS[field];
            if (partner && df.nodes[0][partner] === undefined) df.nodes[0][partner] = NODE_SAMPLES[partner][0];
        });
        expect(trillNodeOf(canvasNode())[field]).toEqual(value);
    });

    test.each(Object.keys(METADATA_SAMPLES))("metadata.%s", async (setting) => {
        await open(serverDoc(spec().dataflow));
        const [value] = METADATA_SAMPLES[setting];
        await fromAnotherTab((df) => {
            df.nodes[0].metadata = { ...(df.nodes[0].metadata ?? {}), [setting]: value };
        });
        expect(trillNodeOf(canvasNode()).metadata?.[setting]).toEqual(value);
    });

    test.each(["n", "m"])("type: the node %s is the other type's, and its connection stays", async (id) => {
        await open(serverDoc(spec().dataflow));
        await fromAnotherTab((df) => {
            df.nodes.find((n: any) => n.id === id).type = NODE_SAMPLES.type[0];
        });
        expect(canvasNode(id).data.nodeType).toBe(NODE_SAMPLES.type[0]);
        expect(api.edges.map((e: any) => e.id)).toEqual(["n-m"]);
        expect(docToDataflow(provider.doc).edges).toEqual(spec().dataflow.edges);
    });
});

describe("a change made on this canvas to a node's field reaches the doc", () => {
    const setOnCanvas = async (trillField: string, value: unknown, metadata = false) => {
        const node = canvasNode();
        if (!metadata && (trillField === "x" || trillField === "y")) {
            const position = { ...node.position, [trillField]: value };
            act(() => api.onNodesChange([{ type: "position", id: "n", position, dragging: false } as any]));
            await flush();
            return;
        }
        const trill = trillNodeOf(node);
        const partner = metadata ? undefined : PARTNERS[trillField];
        const withPartner = partner && trill[partner] === undefined ? { [partner]: NODE_SAMPLES[partner][0] } : {};
        const changed = metadata
            ? { ...trill, metadata: { ...(trill.metadata ?? {}), [trillField]: value } }
            : { ...trill, [trillField]: value, ...withPartner };
        const keys = metadata
            ? METADATA_FIELD_DATA[trillField]
            : [...NODE_FIELD_DATA[trillField], ...(partner ? NODE_FIELD_DATA[partner] : [])];
        act(() => api.updateDataNode("n", { ...node.data, ...canvasDataFor(changed, keys) }));
        await flush();
    };

    test.each(Object.keys(NODE_SAMPLES))("%s", async (field) => {
        await open(serverDoc(spec().dataflow));
        const [, value] = NODE_SAMPLES[field];
        const [first] = NODE_SAMPLES[field];
        // From a value the doc holds to another, so each is a change.
        await setOnCanvas(field, first);
        await setOnCanvas(field, value);
        // The doc holds what a save of this canvas writes.
        expect(trillNodeOf(canvasNode())[field]).toEqual(asSaved(field, value));
        expect(docNode()[field]).toEqual(asSaved(field, value));
    });

    test.each(Object.keys(METADATA_SAMPLES))("metadata.%s", async (setting) => {
        await open(serverDoc(spec().dataflow));
        const [first, value] = METADATA_SAMPLES[setting];
        await setOnCanvas(setting, first, true);
        await setOnCanvas(setting, value, true);
        expect(docNode().metadata?.[setting]).toEqual(value);
    });
});

describe("the dataflow's own fields, connections and scenarios", () => {
    test("another tab's name, goal, description, categories, auto-run and scenarios reach this canvas", async () => {
        await open(serverDoc(spec().dataflow));
        await fromAnotherTab((df) => {
            df.name = "Renamed by Ana";
            df.task = "Find the shade";
            df.description = "Where the trees are";
            df.categories = { city: ["Chicago"] };
            df.autoRun = true;
            df.scenarios = [{ id: "s1", name: "Cool roofs", color: "#4477aa", nodes: ["n"] }];
        });
        expect(api.workflowNameRef.current).toBe("Renamed by Ana");
        expect(api.workflowGoal).toBe("Find the shade");
        expect(api.workflowDescription).toBe("Where the trees are");
        expect(api.workflowCategories).toEqual({ city: ["Chicago"] });
        expect(api.autoRun).toBe(true);
        // Each scenario in a set, with its context and outcomes, as a load takes them.
        expect(api.scenarios).toEqual([{
            id: "s1", name: "Cool roofs", color: "#4477aa", nodes: ["n"], set: "set-s1", context: [], outcomes: ["m"],
        }]);
        expect(api.scenarioSets).toEqual([{ id: "set-s1", name: "Renamed by Ana" }]);
    });

    test("a goal taken out of the doc, as the Undo of a plan that set it can, clears this canvas's", async () => {
        const goaled = { dataflow: { ...spec().dataflow, task: "Find the shade" } };
        await open(serverDoc(goaled.dataflow), goaled);
        expect(api.workflowGoal).toBe("Find the shade");
        await fromAnotherTab((df) => {
            delete df.task;
        });
        expect(api.workflowGoal).toBe("");
    });

    test("this canvas's name, auto-run and scenarios reach the doc, and the server's sections never go from here", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => {
            api.setWorkflowName("Renamed here");
            api.setAutoRun(true);
            api.setScenarios([{ id: "s2", name: "Shade", color: "#228833", nodes: ["m"] }]);
            api.setPackages(["curio.builtin@1", "curio.rasterization@1"]);
        });
        await flush();
        const df = docToDataflow(provider.doc);
        expect(df.name).toBe("Renamed here");
        expect(df.autoRun).toBe(true);
        expect(df.scenarios).toEqual([{
            id: "s2", name: "Shade", color: "#228833", nodes: ["m"], set: "set-s2", context: ["n"], outcomes: [],
        }]);
        expect(df.scenarioSets).toEqual([{ id: "set-s2", name: "Renamed here" }]);
        expect(df.packages).toEqual(["curio.builtin@1"]);
        expect(df.timestamp).toBe(1);
    });

    test("another tab's connection, and its removal, reach this canvas", async () => {
        const dataflow = spec().dataflow;
        dataflow.edges = [];
        await open(serverDoc(dataflow), { dataflow } as any);
        await fromAnotherTab((df) => {
            df.edges.push({ id: "n-m", source: "n", target: "m", sourceHandle: "out", targetHandle: "in" });
        });
        expect(api.edges.map((e: any) => [e.id, e.source, e.target])).toEqual([["n-m", "n", "m"]]);
        await fromAnotherTab((df) => {
            df.edges = [];
        });
        expect(api.edges).toEqual([]);
    });

    test("a connection that comes in a change of its own hands its target the output its source holds", async () => {
        // An agent's plan as the server writes it, after the loader ran: the
        // planned node, then its connection, each a change of its own. The
        // connection lands on a canvas with nothing left to render, where
        // React runs a setNodes updater at once, inside the call.
        const dataflow = spec().dataflow;
        dataflow.nodes = [dataflow.nodes[0]];
        dataflow.edges = [];
        await open(serverDoc(dataflow), { dataflow } as any);
        act(() => api.applyNewOutput({ nodeId: "n", output: { path: "points", dataType: "outputs" } }));
        await flush();
        await fromAnotherTab((df) => {
            df.nodes.push({ id: "m", type: TYPE, x: 600, y: 0, content: "y = 1\n" });
        });
        const before = docToDataflow(provider.doc);
        const after = JSON.parse(JSON.stringify(before));
        after.edges.push({ id: "n-m", source: "n", target: "m", sourceHandle: "out", targetHandle: "in" });
        // No work is left for the canvas, as between two of the server's
        // changes (after each change the canvas sets its suggestion count
        // again, which renders once with nothing new). Two updates that change
        // nothing leave it so even when a render was still due (a timer of the
        // canvas's fit), and nothing runs between them and the connection.
        act(() => api.setOutputs((outputs) => outputs));
        act(() => api.setOutputs((outputs) => outputs));
        act(() => {
            provider.doc.transact(() => applyDataflow(provider.doc, before, after), provider);
        });
        await flush();
        expect(api.edges.map((e: any) => e.id)).toEqual(["n-m"]);
        expect(canvasNode("m").data.input).toEqual({ path: "points", dataType: "outputs" });
        expect(canvasNode("m").data.source).toBe("n");
    });

    test("a connection that lands before the canvas draws its node connects it and hands it the output", async () => {
        const dataflow = spec().dataflow;
        dataflow.nodes = [dataflow.nodes[0]];
        dataflow.edges = [];
        await open(serverDoc(dataflow), { dataflow } as any);
        act(() => api.applyNewOutput({ nodeId: "n", output: { path: "points", dataType: "outputs" } }));
        await flush();
        // The node's change and the connection's, with no render between them.
        const before = docToDataflow(provider.doc);
        const withNode = JSON.parse(JSON.stringify(before));
        withNode.nodes.push({ id: "m", type: TYPE, x: 600, y: 0, content: "y = 1\n" });
        const withEdge = JSON.parse(JSON.stringify(withNode));
        withEdge.edges.push({ id: "n-m", source: "n", target: "m", sourceHandle: "out", targetHandle: "in" });
        await act(async () => {
            provider.doc.transact(() => applyDataflow(provider.doc, before, withNode), provider);
            provider.doc.transact(() => applyDataflow(provider.doc, withNode, withEdge), provider);
        });
        await flush();
        expect(api.edges.map((e: any) => e.id)).toEqual(["n-m"]);
        expect(canvasNode("m").data.input).toEqual({ path: "points", dataType: "outputs" });
    });

    test("a node another tab adds and removes comes and goes, built as a load builds it", async () => {
        await open(serverDoc(spec().dataflow));
        await fromAnotherTab((df) => {
            df.nodes.push({ id: "k", type: TYPE, x: 50, y: 60, content: "z = 1\n" });
        });
        const added = canvasNode("k");
        expect(added.position).toEqual({ x: 50, y: 60 });
        expect(added.data.code).toBe("z = 1\n");
        expect(typeof added.data.outputCallback).toBe("function");
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "k");
        });
        expect(canvasNode("k")).toBeUndefined();
    });

    test("both builders of a node's outputCallback hand on its options: an output that ends no run goes on and leaves the run waiting", async () => {
        // n and m come from the load, with useCode's callback; k and j come
        // from another tab's change, with useDataflowDoc's `runtime`. Run All's
        // first level is n and k, which feed m and j, its next level, which
        // runs once both have ended.
        await open(serverDoc(spec().dataflow));
        await fromAnotherTab((df) => {
            df.nodes.push({ id: "k", type: TYPE, x: 50, y: 60, content: "z = 1\n", saveOutputDataset: false });
            df.nodes.push({ id: "j", type: TYPE, x: 650, y: 60, content: "w = 1\n", saveOutputDataset: false });
            df.edges.push({ id: "k-j", source: "k", target: "j", sourceHandle: "out", targetHandle: "in" });
        });
        expect(api.edges.map((e: any) => e.id).sort()).toEqual(["k-j", "n-m"]);
        const triggersOfM = () => canvasNode("m").data.triggerExec ?? 0;
        const turns: Array<[ending: string, other: string]> = [["k", "n"], ["n", "k"]];
        for (const [ending, other] of turns) {
            act(() => api.playAllNodes());
            await flush();
            expect(api.isRunActive).toBe(true);
            const triggered = triggersOfM();
            act(() => canvasNode(other).data.outputCallback(other, { path: `rows-of-${other}`, dataType: "outputs" }));
            const goesOn = { path: `rows-of-${ending}-that-end-no-run`, dataType: "outputs" };
            act(() => canvasNode(ending).data.outputCallback(ending, goesOn, { endsNoRun: true }));
            await flush();
            // Its rows went on to the nodes it feeds, and the run waits for it.
            if (ending === "n") expect(canvasNode("m").data.input).toEqual(goesOn);
            expect(triggersOfM()).toBe(triggered);
            act(() => canvasNode(ending).data.outputCallback(ending, { path: `rows-of-${ending}`, dataType: "outputs" }));
            await flush();
            expect(triggersOfM()).toBe(triggered + 1);
            act(() => api.cancelRun());
            await flush();
        }
    });

    test("an output its node ran nothing for goes on, and leaves the run waiting and a stale node stale", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => api.playAllNodes());
        await flush();
        expect(api.isRunActive).toBe(true);
        act(() => api.markNodeStale("n"));
        const triggersOfM = () => canvasNode("m").data.triggerExec ?? 0;
        const triggered = triggersOfM();

        // As a chart hands on its input once a selection came back on it.
        const goesOn = { path: "rows-with-a-selection", dataType: "outputs" };
        act(() => canvasNode("n").data.outputCallback("n", goesOn, { ranNothing: true }));
        await flush();
        expect(canvasNode("m").data.input).toEqual(goesOn);
        expect(triggersOfM()).toBe(triggered);
        expect(api.nodeExecStatus.n).toBe("stale");

        act(() => canvasNode("n").data.outputCallback("n", { path: "rows-of-n", dataType: "outputs" }));
        await flush();
        expect(triggersOfM()).toBe(triggered + 1);
        expect(api.nodeExecStatus.n).toBe("executed");
        act(() => api.cancelRun());
        await flush();
    });

    test("a node another tab adds and removes before this canvas draws it stays out of the doc", async () => {
        await open(serverDoc(spec().dataflow));
        // The node's change and its removal, with no render between them.
        const before = docToDataflow(provider.doc);
        const withNode = JSON.parse(JSON.stringify(before));
        withNode.nodes.push({ id: "k", type: TYPE, x: 50, y: 60, content: "z = 1\n" });
        const without = JSON.parse(JSON.stringify(before));
        await act(async () => {
            provider.doc.transact(() => applyDataflow(provider.doc, before, withNode), provider);
            provider.doc.transact(() => applyDataflow(provider.doc, withNode, without), provider);
        });
        await flush();
        await flush();
        // This canvas's writes, after it drew what came, never put it back.
        expect(docToDataflow(provider.doc).nodes.map((n: any) => n.id)).toEqual(["n", "m"]);
        expect(canvasNode("k")).toBeUndefined();
    });

    test("a connection another tab makes and removes before this canvas draws it stays out of the doc", async () => {
        const dataflow = spec().dataflow;
        dataflow.edges = [];
        await open(serverDoc(dataflow), { dataflow } as any);
        act(() => api.applyNewOutput({ nodeId: "n", output: { path: "points", dataType: "outputs" } }));
        await flush();
        // The connection's change and its removal, with no render between them.
        const before = docToDataflow(provider.doc);
        const withEdge = JSON.parse(JSON.stringify(before));
        withEdge.edges.push({ id: "n-m", source: "n", target: "m", sourceHandle: "out", targetHandle: "in" });
        const without = JSON.parse(JSON.stringify(before));
        await act(async () => {
            provider.doc.transact(() => applyDataflow(provider.doc, before, withEdge), provider);
            provider.doc.transact(() => applyDataflow(provider.doc, withEdge, without), provider);
        });
        await flush();
        await flush();
        // This canvas's writes, after it drew what came, never put it back.
        expect(provider.doc.getMap("edges").has("n-m")).toBe(false);
        expect(api.edges).toEqual([]);
        // What it handed its target went with it.
        expect(canvasNode("m").data.input).toBe("");
    });

    test("a node another tab adds and moves before this canvas draws it keeps the move", async () => {
        await open(serverDoc(spec().dataflow));
        // The node's change and its move, with no render between them.
        const before = docToDataflow(provider.doc);
        const withNode = JSON.parse(JSON.stringify(before));
        withNode.nodes.push({ id: "k", type: TYPE, x: 50, y: 60, content: "z = 1\n" });
        const moved = JSON.parse(JSON.stringify(withNode));
        moved.nodes.find((n: any) => n.id === "k").x = 70;
        await act(async () => {
            provider.doc.transact(() => applyDataflow(provider.doc, before, withNode), provider);
            provider.doc.transact(() => applyDataflow(provider.doc, withNode, moved), provider);
        });
        await flush();
        await flush();
        // This canvas's writes never put the first place back.
        expect(docNode("k").x).toBe(70);
        expect(canvasNode("k").position).toEqual({ x: 70, y: 60 });
    });

    test("this canvas's removal of a node takes it and its connections out of the doc", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => api.applyReviewedRemovals(["m"], ["n-m"]));
        await flush();
        const df = docToDataflow(provider.doc);
        expect(df.nodes.map((n: any) => n.id)).toEqual(["n"]);
        expect(df.edges).toEqual([]);
    });

    test("a connection to a node another tab removed goes from this canvas and stays in the doc, for the server to take out", async () => {
        await open(serverDoc(spec().dataflow));
        await fromAnotherTab((df) => {
            df.nodes.push({ ...spec().dataflow.nodes[1], id: "k", x: 1200 });
        });
        expect(canvasNode("k")).toBeDefined();
        connect("m", "k");
        await flush();
        const drawn = api.edges.find((e: any) => e.target === "k")?.id as string;
        expect(drawn).toBeTruthy();
        expect(provider.doc.getMap("edges").has(drawn)).toBe(true);

        // The other tab had not seen the connection: it removes the node alone.
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "k");
        });

        expect(api.edges.map((e: any) => e.id)).not.toContain(drawn);
        // The server takes it out and tells this tab who removed the node
        // (`dataflow_docs._drop_dangling_connections`), which it can only do
        // while this tab's writer leaves it in.
        expect(provider.doc.getMap("edges").has(drawn)).toBe(true);
    });

    test("a tab that comes back sends the connection it drew offline to a node removed meanwhile, never its take-out, so the server sees it", async () => {
        const dataflow: any = spec().dataflow;
        dataflow.nodes.push({ ...dataflow.nodes[1], id: "k", x: 1200 });
        // The server's doc, which this tab synced with before its socket dropped.
        const server = new Y.Doc();
        dataflowToDoc(dataflow, server, "doc-1");
        const held = new DataflowDocProvider(PROJECT, { canWrite: true });
        Y.applyUpdate(held.doc, Y.encodeStateAsUpdate(server), held);
        held.synced = true;
        await open(held, { dataflow: JSON.parse(JSON.stringify(dataflow)) });

        // Offline, this tab connects m to k, and another tab, which never
        // sees that, removes k.
        expect(canvasNode("k")).toBeDefined();
        connect("m", "k");
        await flush();
        const drawn = api.edges.find((e: any) => e.target === "k")?.id as string;
        expect(drawn).toBeTruthy();
        expect(held.doc.getMap("edges").has(drawn)).toBe(true);
        const before = docToDataflow(server);
        const after = JSON.parse(JSON.stringify(before));
        after.nodes = after.nodes.filter((n: any) => n.id !== "k");
        server.transact(() => applyDataflow(server, before, after));

        // It comes back. The server answers its step 1 as `_start` does: its
        // step 2, which this canvas takes before the next message comes, then
        // its own step 1, which this tab answers with all the server lacks of
        // its changes in one update, then the start's ack, which sends what
        // the tab held.
        const socket = new RoomSocket();
        act(() => held.attach(socket));
        const [start] = socket.sent;
        await act(async () => {
            socket.receive((encoder) => syncProtocol.writeSyncStep2(encoder, server, Y.encodeStateVector(held.doc)));
        });
        await flush();
        expect(api.edges.map((e: any) => e.id)).not.toContain(drawn);
        await act(async () => {
            socket.receive((encoder) => syncProtocol.writeSyncStep1(encoder, server));
        });
        await act(async () => start.ack?.({ ok: true, docId: "doc-1" }));
        await flush();

        // The server applies each update in turn and reads its connections
        // between them, as `_apply_updates` does: the one this tab drew must
        // show, so the rule takes it out and tells this tab who removed k.
        const shown: boolean[] = [];
        for (const { message } of socket.sent.slice(1)) {
            const decoder = decoding.createDecoder(message);
            if (decoding.readVarUint(decoder) !== 0) continue;
            syncProtocol.readSyncMessage(decoder, encoding.createEncoder(), server, "tab");
            shown.push(server.getMap("edges").has(drawn));
        }
        expect(shown.length).toBeGreaterThan(0);
        expect(shown).toContain(true);
        expect(held.doc.getMap("edges").has(drawn)).toBe(true);
    });
});

describe("scenario sets, a chip's size and a node's one name go both ways", () => {
    /** The dataflow with node n a chip resized to 300 by 80, named, and two
     *  scenarios in two sets. */
    function withSets() {
        const loaded = spec();
        Object.assign(loaded.dataflow.nodes[0], {
            minimized: true, minimizedWidth: 300, minimizedHeight: 80, title: "Shadow study",
        });
        Object.assign(loaded.dataflow, {
            scenarios: [
                { id: "a", name: "Heights", color: "#4477aa", nodes: ["n"], set: "set-a", context: [], outcomes: [] },
                { id: "b", name: "Roofs", color: "#228833", nodes: ["m"], set: "set-b", context: [], outcomes: [] },
            ],
            scenarioSets: [{ id: "set-a", name: "Tall towers" }, { id: "set-b", name: "Green roofs" }],
        });
        return loaded;
    }

    test("another tab's chip size reaches this canvas", async () => {
        await open(serverDoc(spec().dataflow));
        await fromAnotherTab((df) => {
            Object.assign(df.nodes[0], { minimized: true, minimizedWidth: 300, minimizedHeight: 80 });
        });
        expect([canvasNode().data.minimizedWidth, canvasNode().data.minimizedHeight]).toEqual([300, 80]);
        expect(trillNodeOf(canvasNode())).toMatchObject({ minimizedWidth: 300, minimizedHeight: 80 });
    });

    test("a canvas opened from the doc, as a reload opens it, keeps the chip's size, the name and the sets", async () => {
        const held = serverDoc(withSets().dataflow);
        // What a reload gets: the doc's state, sent whole, read back as Trill.
        const reloaded = new Y.Doc();
        Y.applyUpdate(reloaded, Y.encodeStateAsUpdate(held.doc));
        await open(held, { dataflow: docToDataflow(reloaded) } as any);
        expect([canvasNode().data.minimizedWidth, canvasNode().data.minimizedHeight]).toEqual([300, 80]);
        expect(canvasNode().data.title).toBe("Shadow study");
        expect(api.scenarioSets).toEqual([{ id: "set-a", name: "Tall towers" }, { id: "set-b", name: "Green roofs" }]);
    });

    test("another tab's renamed set reaches this canvas", async () => {
        await open(serverDoc(withSets().dataflow), withSets());
        await fromAnotherTab((df) => {
            df.scenarioSets = [{ id: "set-a", name: "Tall towers, by Ana" }, { id: "set-b", name: "Green roofs" }];
        });
        expect(api.scenarioSets).toEqual([{ id: "set-a", name: "Tall towers, by Ana" }, { id: "set-b", name: "Green roofs" }]);
    });

    test("this canvas's sets reach the doc, each scenario in its set", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => {
            api.setScenarios(
                [{ id: "s2", name: "Shade", color: "#228833", nodes: ["m"], set: "set-s2", context: ["n"], outcomes: [] }],
                [{ id: "set-s2", name: "Shade study" }],
            );
        });
        await flush();
        const df = docToDataflow(provider.doc);
        expect(df.scenarioSets).toEqual([{ id: "set-s2", name: "Shade study" }]);
        expect(df.scenarios).toEqual([
            { id: "s2", name: "Shade", color: "#228833", nodes: ["m"], set: "set-s2", context: ["n"], outcomes: [] },
        ]);
    });

    test("a header an older save holds beside the title is no name on this canvas", async () => {
        const dataflow = spec().dataflow;
        Object.assign(dataflow.nodes[0], { title: "Shadow study", metadata: { packageTemplateLabel: "Old header" } });
        await open(serverDoc(dataflow), { dataflow } as any);
        expect(canvasNode().data.title).toBe("Shadow study");
        expect(canvasNode().data.packageTemplateLabel).toBeUndefined();
        await fromAnotherTab((df) => {
            df.nodes[0].title = "Shade at noon";
            df.nodes[0].metadata = { packageTemplateLabel: "An older header" };
        });
        expect(canvasNode().data.title).toBe("Shade at noon");
        expect(canvasNode().data.packageTemplateLabel).toBeUndefined();
    });
});

describe("an empty outcomes list takes what its scenario feeds, as every save fills it", () => {
    /** Scenario s1, node n alone in its box, with *outcomes* as given. */
    const s1 = (outcomes: string[]) => ({
        id: "s1", name: "Heights", color: "#4477aa", nodes: ["n"], set: "set-s1", context: [] as string[], outcomes,
    });
    const SETS = [{ id: "set-s1", name: "Tall towers" }];

    /** The dataflow, where n feeds m, with s1's *outcomes* as given. */
    function feeding(outcomes: string[]) {
        const loaded = spec();
        Object.assign(loaded.dataflow, { scenarios: [s1(outcomes)], scenarioSets: SETS });
        return loaded;
    }

    test("a list emptied here while its scenario feeds a node is filled again, in the doc and on this canvas", async () => {
        // The owner's call (12-09), and its cost: a person can no longer
        // keep the list empty for a scenario that feeds something.
        await open(serverDoc(feeding(["m"]).dataflow), feeding(["m"]));
        expect(api.scenarios).toEqual([s1(["m"])]);
        act(() => {
            api.setScenarios([s1([])], SETS);
        });
        await flush();
        expect(docToDataflow(provider.doc).scenarios).toEqual([s1(["m"])]);
        expect(api.scenarios).toEqual([s1(["m"])]);
    });

    test("a connection drawn here fills an empty list, in the doc and on this canvas, and the list it filled is kept as picked", async () => {
        const loaded = feeding([]);
        loaded.dataflow.edges = [];
        loaded.dataflow.nodes.push({
            id: "k", type: TYPE, x: 1200, y: 0, content: "z = 1\n", out: "DEFAULT", in: "DEFAULT", goal: "",
            saveOutputDataset: false,
        });
        await open(serverDoc(loaded.dataflow), loaded);
        // Feeding nothing, its list stays empty.
        expect(api.scenarios).toEqual([s1([])]);
        connect("n", "m");
        await flush();
        expect(docToDataflow(provider.doc).scenarios).toEqual([s1(["m"])]);
        expect(api.scenarios).toEqual([s1(["m"])]);
        // Filled, the list is kept as a picked one: a later connection adds nothing to it.
        connect("n", "k");
        await flush();
        expect(docToDataflow(provider.doc).edges.map((e: any) => e.target).sort()).toEqual(["k", "m"]);
        expect(docToDataflow(provider.doc).scenarios).toEqual([s1(["m"])]);
        expect(api.scenarios).toEqual([s1(["m"])]);
    });

    test("a connection deleted here drops from the list the node its scenario no longer feeds, in the doc and on this canvas", async () => {
        // The owner's call (12-09): each save drops from a scenario's
        // outcomes every node it no longer feeds, picked or filled.
        const loaded = feeding(["m", "k"]);
        loaded.dataflow.nodes.push({
            id: "k", type: TYPE, x: 1200, y: 0, content: "z = 1\n", out: "DEFAULT", in: "DEFAULT", goal: "",
            saveOutputDataset: false,
        });
        loaded.dataflow.edges.push({ id: "n-k", source: "n", target: "k", sourceHandle: "out", targetHandle: "in" });
        await open(serverDoc(loaded.dataflow), loaded);
        expect(api.scenarios).toEqual([s1(["m", "k"])]);
        const doomed = api.edges.filter((e: any) => e.id === "n-m");
        expect(doomed).toHaveLength(1);
        act(() => {
            api.onEdgesDelete(doomed);
            api.onEdgesChange(doomed.map((e: any) => ({ type: "remove", id: e.id })) as any);
        });
        await flush();
        expect(docToDataflow(provider.doc).edges.map((e: any) => e.id)).toEqual(["n-k"]);
        expect(docToDataflow(provider.doc).scenarios).toEqual([s1(["k"])]);
        expect(api.scenarios).toEqual([s1(["k"])]);
    });

    test("another writer's one change that takes the connection away and empties the list, as a plan's Undo does, leaves it empty here", async () => {
        await open(serverDoc(feeding(["m"]).dataflow), feeding(["m"]));
        await fromAnotherTab((df) => {
            df.edges = [];
            df.scenarios[0].outcomes = [];
        });
        // The list is read against the connections that change leaves, not
        // those the canvas held before it: s1 feeds nothing now.
        expect(api.edges).toEqual([]);
        expect(api.scenarios).toEqual([s1([])]);
        expect(docToDataflow(provider.doc).scenarios).toEqual([s1([])]);
    });
});

describe("what the canvas changes in place, with no new node", () => {
    test("an editor's own copy of its code never reaches the doc, and a writer's code does", async () => {
        await open(serverDoc(spec().dataflow));
        // What a spec editor floats while it mounts, before its spec lands,
        // and what any editor's copy holds of the code it shows: never the doc's.
        canvasNode().data.code = "{}";
        act(() => api.updateDataNode("m", { ...canvasNode("m").data, title: "A later change" }));
        await flush();
        expect(docNode("m").title).toBe("A later change");
        expect(docNode().content).toBe("x = 1\n");

        // A writer of the node's code (a drop, an agent, a rewrite) sets it as
        // the node's code, which the doc takes.
        act(() => api.updateDefaultCode("n", "x = 2\n"));
        await flush();
        expect(docNode().content).toBe("x = 2\n");
    });

    test("a widget's value set in place reaches the doc when its editor says so", async () => {
        const dataflow: any = spec().dataflow;
        dataflow.nodes[0].metadata = { widgets: [{ name: "rows", type: "number", default: 5, value: 5 }] };
        await open(serverDoc(dataflow), { dataflow } as any);
        const data = canvasNode().data;
        // As the node's Widgets tab sets a value (`NodeEditor.updateWidgets`).
        data.widgets = data.widgets.map((widget: any) => ({ ...widget, value: 9 }));
        act(() => api.dataflowDoc!.noteNodeData("n"));
        await flush();
        expect(docNode().metadata.widgets[0].value).toBe(9);
    });

    test("a node or a connection added twice with one id is on the canvas once", async () => {
        await open(serverDoc(spec().dataflow));
        const node = buildCodeNode(TYPE, nodeMetaFromTrill({ id: "k", type: TYPE, x: 5, y: 5, content: "z = 1\n" }, () => ({ x: 0, y: 0 })), {
            pythonInterpreter: {}, jsInterpreter: {}, outputCallback: null, interactionsCallback: null,
            propagationCallback: null, defaultSaveOutputDataset: false, position: () => ({ x: 0, y: 0 }),
        });
        // The doc's change and an agent's apply, before the canvas renders.
        act(() => {
            api.addNode(node, undefined, false);
            api.addNode({ ...node }, undefined, false);
        });
        await flush();
        expect(api.nodes.filter((n: any) => n.id === "k")).toHaveLength(1);
        const edge = { id: "k-m", source: "k", target: "m", sourceHandle: "out", targetHandle: "in", data: {} };
        act(() => {
            api.onEdgesChange([{ type: "add", item: edge }] as any);
            api.onEdgesChange([{ type: "add", item: { ...edge } }] as any);
        });
        await flush();
        expect(api.edges.filter((e: any) => e.id === "k-m")).toHaveLength(1);
        expect(docToDataflow(provider.doc).nodes.filter((n: any) => n.id === "k")).toHaveLength(1);
    });

    test("a selection tag set in place reaches the doc when its editor says so", async () => {
        const dataflow: any = spec().dataflow;
        dataflow.nodes[0].metadata = { selections: [{ name: "picked", node: "m", column: "id", ids: [1] }] };
        await open(serverDoc(dataflow), { dataflow } as any);
        const data = canvasNode().data;
        data.selections = data.selections.map((tag: any) => ({ ...tag, ids: [1, 2] }));
        act(() => api.dataflowDoc!.noteNodeData("n"));
        await flush();
        expect(docNode().metadata.selections[0].ids).toEqual([1, 2]);
    });
});

/** Every update this tab's canvas writes into *held*'s doc from now on, each
 *  as the readable runs of its bytes, so a failure says what was written. */
function canvasWrites(held: DataflowDocProvider): () => string[] {
    const written: string[] = [];
    held.doc.on("update", (update: Uint8Array, origin: unknown) => {
        if (origin !== CANVAS_ORIGIN) return;
        const text = Array.from(update, (byte) => (byte >= 32 && byte < 127 ? String.fromCharCode(byte) : " ")).join("");
        written.push(text.replace(/ +/g, " ").trim());
    });
    return () => written;
}

describe("what another writer brings, this tab takes and writes none of back", () => {
    // Found by #1636's dev check (11-26): the open tab wrote the settings its
    // canvas gives a node into each node a plan's step brought, between the
    // plan's writes, and the plan's Undo was refused.
    test("a node as a plan's step writes it, with none of the settings the canvas gives a node", async () => {
        await open(serverDoc(spec().dataflow));
        const written = canvasWrites(provider);
        await fromAnotherTab((df) => {
            df.nodes.push({ id: "k", type: TYPE, x: 50, y: 60, title: "Cities table",
                goal: "Build a table of three cities", content: "", metadata: {} });
        });
        expect(canvasNode("k")).toBeDefined();
        expect(written()).toEqual([]);
        const noDefaults = () => {
            const held = docNode("k");
            for (const field of ["saveOutputDataset", "in", "out"]) expect(held).not.toHaveProperty(field);
            expect(held.metadata?.keywords).toBeUndefined();
        };
        noDefaults();

        // What this tab changes in the node after is written, and only that.
        act(() => api.updateDataNode("k", { ...canvasNode("k").data, title: "Three cities" }));
        await flush();
        expect(docNode("k").title).toBe("Three cities");
        noDefaults();
    });

    test("a node the doc holds that the file did not, which the canvas takes at the bind", async () => {
        const live: any = spec().dataflow;
        live.nodes.push({ id: "k", type: TYPE, x: 50, y: 60, title: "Cities table", content: "" });
        const held = serverDoc(live);
        const written = canvasWrites(held);
        await open(held, spec());
        expect(canvasNode("k")).toBeDefined();
        expect(written()).toEqual([]);
        expect(docNode("k")).not.toHaveProperty("saveOutputDataset");
    });

    test("a connection that names no handles, which the canvas draws on its default ones", async () => {
        const dataflow = spec().dataflow;
        dataflow.edges = [];
        await open(serverDoc(dataflow), { dataflow } as any);
        const written = canvasWrites(provider);
        await fromAnotherTab((df) => {
            df.edges.push({ id: "n-m", source: "n", target: "m" });
        });
        expect(api.edges.map((e: any) => [e.id, e.sourceHandle, e.targetHandle])).toEqual([["n-m", "out", "in"]]);
        expect(written()).toEqual([]);
        expect(docToDataflow(provider.doc).edges).toEqual([{ id: "n-m", source: "n", target: "m" }]);
    });

    test("a node's setting taken out of the doc, which the canvas then shows at its default", async () => {
        await open(serverDoc(spec().dataflow));
        const fallback = api.defaultSaveOutputDataset;
        await fromAnotherTab((df) => {
            df.nodes[0].saveOutputDataset = !fallback;
        });
        expect(canvasNode().data.saveOutputDataset).toBe(!fallback);
        const written = canvasWrites(provider);
        // As a version put back that never had it.
        await fromAnotherTab((df) => {
            delete df.nodes[0].saveOutputDataset;
        });
        expect(canvasNode().data.saveOutputDataset).toBe(fallback);
        expect(written()).toEqual([]);
        expect(docNode()).not.toHaveProperty("saveOutputDataset");
    });

    test("a widget with no default, which the canvas gives one", async () => {
        await open(serverDoc(spec().dataflow));
        const written = canvasWrites(provider);
        await fromAnotherTab((df) => {
            df.nodes[0].metadata = { ...(df.nodes[0].metadata ?? {}), widgets: [{ name: "rows", type: "number" }] };
        });
        expect(canvasNode().data.widgets).toHaveLength(1);
        expect(canvasNode().data.widgets[0]).toHaveProperty("default");
        expect(written()).toEqual([]);
        expect(docNode().metadata.widgets[0]).not.toHaveProperty("default");
    });

    test("a goal taken out of the doc, as the Undo of a plan that set it can", async () => {
        const goaled = { dataflow: { ...spec().dataflow, task: "Find the shade" } };
        await open(serverDoc(goaled.dataflow), goaled);
        const written = canvasWrites(provider);
        await fromAnotherTab((df) => {
            delete df.task;
        });
        expect(api.workflowGoal).toBe("");
        expect(written()).toEqual([]);
        expect(docToDataflow(provider.doc)).not.toHaveProperty("task");
    });
});

describe("binding", () => {
    test("opening a dataflow writes nothing into its doc", async () => {
        const held = serverDoc(spec().dataflow);
        const written: Uint8Array[] = [];
        held.doc.on("update", (update: Uint8Array, origin: unknown) => {
            if (origin !== held) written.push(update);
        });
        await open(held);
        expect(api.nodes.map((n: any) => n.id).sort()).toEqual(["m", "n"]);
        expect(written).toEqual([]);
    });

    test("what another tab typed after the file was read reaches the canvas at the first sync", async () => {
        const live = spec().dataflow;
        live.nodes[0].content = "x = 1\n# typed meanwhile\n";
        await open(serverDoc(live), spec());
        expect(canvasNode().data.code).toBe("x = 1\n# typed meanwhile\n");
    });

    test("a node this canvas removed before its doc was there stays out of the doc at the bind", async () => {
        // The room joins the tab a moment after the dataflow opens, and a node
        // went from the canvas meanwhile. The doc still holds it as the file
        // did: the bind must not put it back, and its write takes it out.
        const held = serverDoc(spec().dataflow);
        provider = held;
        setCurrentProject(PROJECT, []);
        let joined!: (binding: DocBinding) => void;
        const Room: React.FC<{ children: React.ReactNode }> = ({ children }) => {
            const [binding, setBinding] = React.useState<DocBinding | null>(null);
            joined = setBinding;
            return <DataflowDocContext.Provider value={binding}>{children}</DataflowDocContext.Provider>;
        };
        render(
            <Room>
                <ReactFlowProvider>
                    <FlowProvider>
                        <Bridge />
                    </FlowProvider>
                </ReactFlowProvider>
            </Room>,
        );
        await flush();
        act(() => {
            code.loadTrill(spec());
        });
        await flush();
        await flush();
        act(() => api.applyReviewedRemovals(["m"], ["n-m"]));
        await flush();
        expect(canvasNode("m")).toBeUndefined();

        act(() => joined({ provider: held, synced: true }));
        await flush();
        await flush();

        expect(docToDataflow(held.doc).nodes.map((n: any) => n.id)).toEqual(["n"]);
        expect(docToDataflow(held.doc).edges).toEqual([]);
        expect(canvasNode("m")).toBeUndefined();
    });

    test("what this canvas changed before its doc was there reaches the doc at the bind", async () => {
        // The room joins the tab a moment after the dataflow opens. The canvas
        // took its load only once the doc was there, so a change made before
        // was part of the load the bind compared with, and never reached the
        // doc; no save carries it now.
        const held = serverDoc(spec().dataflow);
        provider = held;
        setCurrentProject(PROJECT, []);
        let joined!: (binding: DocBinding) => void;
        const Room: React.FC<{ children: React.ReactNode }> = ({ children }) => {
            const [binding, setBinding] = React.useState<DocBinding | null>(null);
            joined = setBinding;
            return <DataflowDocContext.Provider value={binding}>{children}</DataflowDocContext.Provider>;
        };
        render(
            <Room>
                <ReactFlowProvider>
                    <FlowProvider>
                        <Bridge />
                    </FlowProvider>
                </ReactFlowProvider>
            </Room>,
        );
        await flush();
        act(() => {
            code.loadTrill(spec());
        });
        await flush();
        await flush();
        act(() => api.updateDataNode("n", { ...canvasNode().data, title: "Named before the doc was there" }));
        await flush();
        expect(docNode().title).toBeUndefined();

        act(() => joined({ provider: held, synced: true }));
        await flush();
        await flush();

        expect(docNode().title).toBe("Named before the doc was there");
        expect(canvasNode().data.title).toBe("Named before the doc was there");
        // Bound now, the canvas holds nothing the doc does not keep.
        expect(api.projectDirty).toBe(false);
    });

    test("a connection the file held to a node someone removed before the first sync stays out of the doc", async () => {
        // This tab read the file; another tab then removed k, which took its
        // connection out too. This tab never drew that connection: written
        // back, it would reach the server, which takes it out again and tells
        // this tab its connection was not kept.
        const loaded: any = spec();
        loaded.dataflow.nodes.push({ ...loaded.dataflow.nodes[1], id: "k", x: 1200 });
        loaded.dataflow.edges.push({ id: "m-k", source: "m", target: "k", sourceHandle: "out", targetHandle: "in" });
        const held = serverDoc(spec().dataflow);
        const holds: boolean[] = [];
        held.doc.on("update", (_update: Uint8Array, origin: unknown) => {
            if (origin !== held) holds.push(held.doc.getMap("edges").has("m-k"));
        });
        await open(held, loaded);

        expect(canvasNode("k")).toBeUndefined();
        expect(api.edges.map((e: any) => e.id)).not.toContain("m-k");
        expect(holds).not.toContain(true);
        expect(held.doc.getMap("edges").has("m-k")).toBe(false);
    });

    test("a connection this canvas drew before its doc was there, to a node removed meanwhile, reaches the doc at the bind", async () => {
        // The file held k, and another tab removed it before this tab's first
        // sync. The connection reaches the doc all the same, so the server
        // takes it out and tells this tab who removed k
        // (`dataflow_docs._drop_dangling_connections`).
        const loaded: any = spec();
        loaded.dataflow.nodes.push({ ...loaded.dataflow.nodes[1], id: "k", x: 1200 });
        const held = serverDoc(spec().dataflow);
        provider = held;
        setCurrentProject(PROJECT, []);
        let joined!: (binding: DocBinding) => void;
        const Room: React.FC<{ children: React.ReactNode }> = ({ children }) => {
            const [binding, setBinding] = React.useState<DocBinding | null>(null);
            joined = setBinding;
            return <DataflowDocContext.Provider value={binding}>{children}</DataflowDocContext.Provider>;
        };
        render(
            <Room>
                <ReactFlowProvider>
                    <FlowProvider>
                        <Bridge />
                    </FlowProvider>
                </ReactFlowProvider>
            </Room>,
        );
        await flush();
        act(() => {
            code.loadTrill(loaded);
        });
        await flush();
        await flush();
        expect(canvasNode("k")).toBeDefined();
        connect("m", "k");
        await flush();
        const drawn = api.edges.find((e: any) => e.target === "k")?.id as string;
        expect(drawn).toBeTruthy();
        expect(held.doc.getMap("edges").has(drawn)).toBe(false);

        act(() => joined({ provider: held, synced: true }));
        await flush();
        await flush();

        expect(canvasNode("k")).toBeUndefined();
        expect(api.edges.map((e: any) => e.id)).not.toContain(drawn);
        expect(held.doc.getMap("edges").has(drawn)).toBe(true);
    });

    test("a bound canvas's history is the server's: the versions its load recorded go, and its edits record none", async () => {
        await open(serverDoc(spec().dataflow));
        const history = serverHistory();
        expect(history?.projectId).toBe(PROJECT);
        expect(history?.reads()).toBe(true);
        expect(history?.codeOf("n")).toBe("x = 1\n");
        expect(history?.codeOf("gone")).toBeUndefined();
        expect(TrillGenerator.provenanceJSON.nodes).toEqual([]);

        const node = buildCodeNode(TYPE, nodeMetaFromTrill({ id: "k", type: TYPE, x: 5, y: 5, content: "z = 1\n" }, () => ({ x: 0, y: 0 })), {
            pythonInterpreter: {}, jsInterpreter: {}, outputCallback: null, interactionsCallback: null,
            propagationCallback: null, defaultSaveOutputDataset: false, position: () => ({ x: 0, y: 0 }),
        });
        act(() => api.addNode(node, undefined, true));
        await flush();
        expect(docNode("k")).toBeDefined();
        expect(TrillGenerator.provenanceJSON.nodes).toEqual([]);
        expect(history?.codeOf("k")).toBe("z = 1\n");
    });

    test("a load of the bound dataflow binds again, and the versions its replay recorded go", async () => {
        await open(serverDoc(spec().dataflow));
        const first = serverHistory();
        expect(first).not.toBeNull();
        act(() => {
            code.loadTrill(spec());
        });
        await flush();
        await flush();
        const again = serverHistory();
        expect(again).not.toBeNull();
        expect(again).not.toBe(first);
        expect(TrillGenerator.provenanceJSON.nodes).toEqual([]);
    });

    test("a watcher's canvas takes the doc's changes and writes none", async () => {
        const held = serverDoc(spec().dataflow, false);
        await open(held);
        act(() => api.updateDataNode("n", { ...canvasNode().data, title: "A watcher's title" }));
        await flush();
        expect(docNode().title).toBeUndefined();
        await fromAnotherTab((df) => {
            df.nodes[0].goal = "From the owner";
        });
        expect(canvasNode().data.goal).toBe("From the owner");
    });

    test("another tab's drag moves the node live and writes nothing; its drop sets the place", async () => {
        await open(serverDoc(spec().dataflow));
        const written: unknown[] = [];
        provider.doc.on("update", (_u: Uint8Array, origin: unknown) => written.push(origin));
        const other = new (require("y-protocols/awareness").Awareness)(new Y.Doc());
        const relay = () => {
            const { encodeAwarenessUpdate, applyAwarenessUpdate } = require("y-protocols/awareness");
            applyAwarenessUpdate(provider.awareness, encodeAwarenessUpdate(other, [other.clientID]), provider);
        };
        await act(async () => {
            other.setLocalState({ user: { name: "Ana" }, drag: { nodes: { n: { x: 75, y: 90 } } } });
            relay();
        });
        await flush();
        expect(canvasNode().position).toEqual({ x: 75, y: 90 });
        expect(written).toEqual([]);

        await act(async () => {
            other.setLocalState({ user: { name: "Ana" }, drag: null });
            relay();
        });
        await fromAnotherTab((df) => {
            df.nodes[0].x = 80;
            df.nodes[0].y = 95;
        });
        expect(canvasNode().position).toEqual({ x: 80, y: 95 });
        expect(docNode().x).toBe(80);
        other.destroy();
    });

    test("this tab's fast drag shows the others where it stops before the drop, and the drop is the last they hear", async () => {
        await open(serverDoc(spec().dataflow));
        const { Awareness, encodeAwarenessUpdate, applyAwarenessUpdate } = require("y-protocols/awareness");
        const other = new Awareness(new Y.Doc());
        // The other tab gets this tab's state each time its provider sends it.
        const relay = () => {
            applyAwarenessUpdate(other, encodeAwarenessUpdate(provider.awareness, [provider.awareness.clientID]), "server");
        };
        provider.awareness.on("update", relay);
        // React Flow's changes as MainCanvas hands them on: to the doc's
        // bridge, then to the canvas.
        const handOn: FlowApi["onNodesChange"] = (changes) => {
            act(() => {
                api.dataflowDoc!.noteDrag(changes);
                api.onNodesChange(changes);
            });
        };
        const moveTo = (x: number, y: number) => handOn([{ type: "position", id: "n", position: { x, y }, dragging: true }]);
        // Where the other tab shows the node this tab drags.
        const seen = () => remoteDrags(other).get("n");
        jest.useFakeTimers();
        try {
            // A fast drag: its second and third moves come within 50 ms of
            // the first, which the others see at once.
            moveTo(10, 10);
            act(() => jest.advanceTimersByTime(10));
            moveTo(20, 20);
            act(() => jest.advanceTimersByTime(10));
            moveTo(30, 30);
            expect(seen()).toEqual({ x: 10, y: 10 });

            // The pointer holds still: the place it stopped on reaches the
            // others once the 50 ms have passed, before any drop.
            act(() => jest.advanceTimersByTime(60));
            expect(seen()).toEqual({ x: 30, y: 30 });

            // One more move, held back, then the drop at once: the others
            // hear the drop last, and the doc gets the place it ends on.
            moveTo(40, 40);
            handOn([{ type: "position", id: "n", dragging: false }]);
            act(() => jest.advanceTimersByTime(100));
            expect(seen()).toBeUndefined();
            expect(docNode()).toMatchObject({ x: 40, y: 40 });
        } finally {
            jest.useRealTimers();
            provider.awareness.off("update", relay);
            other.destroy();
        }
    });

    test("a node another tab removes while this tab edits its code says who, and Put it back adds it again", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => provider.awareness.setLocalStateField("editing", "n"));
        const other = new (require("y-protocols/awareness").Awareness)(new Y.Doc());
        const { encodeAwarenessUpdate, applyAwarenessUpdate } = require("y-protocols/awareness");
        await act(async () => {
            other.setLocalState({ user: { name: "Fabio" }, removed: { nodes: ["n"], at: Date.now() } });
            applyAwarenessUpdate(provider.awareness, encodeAwarenessUpdate(other, [other.clientID]), provider);
        });
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "n");
            df.edges = [];
        });
        expect(canvasNode()).toBeUndefined();
        const [message, , options] = mockShowToast.mock.calls.find(([text]) => /removed this node/.test(text)) ?? [];
        expect(message).toBe("Fabio removed this node while you were editing it.");
        expect(options?.action?.label).toBe("Put it back");

        await act(async () => options.action.onClick());
        await flush();
        expect(canvasNode()?.data?.code).toBe("x = 1\n");
        expect(docNode()?.content).toBe("x = 1\n");
        expect(docToDataflow(provider.doc).edges.map((e: any) => [e.source, e.target])).toEqual([["n", "m"]]);
        other.destroy();
    });

    test("Put it back hands the node it puts back the output its source holds", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => api.applyNewOutput({ nodeId: "n", output: { path: "points", dataType: "outputs" } }));
        await flush();
        act(() => provider.awareness.setLocalStateField("editing", "m"));
        const other = new (require("y-protocols/awareness").Awareness)(new Y.Doc());
        const { encodeAwarenessUpdate, applyAwarenessUpdate } = require("y-protocols/awareness");
        await act(async () => {
            other.setLocalState({ user: { name: "Fabio" }, removed: { nodes: ["m"], at: Date.now() } });
            applyAwarenessUpdate(provider.awareness, encodeAwarenessUpdate(other, [other.clientID]), provider);
        });
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "m");
            df.edges = [];
        });
        expect(canvasNode("m")).toBeUndefined();
        const [, , options] = mockShowToast.mock.calls.find(([text]) => /removed this node/.test(text)) ?? [];
        expect(options?.action?.label).toBe("Put it back");

        // The node comes back as this tab last had it, with no input of its
        // own: what it holds after is what its connection handed it.
        await act(async () => options.action.onClick());
        await flush();
        expect(api.edges.map((e: any) => [e.source, e.target])).toEqual([["n", "m"]]);
        expect(canvasNode("m")?.data?.input).toEqual({ path: "points", dataType: "outputs" });
        expect(canvasNode("m")?.data?.source).toBe("n");
        other.destroy();
    });

    test("a node an agent removes while this tab edits its code names the agent as its chip does", async () => {
        await open(serverDoc(spec().dataflow));
        act(() => provider.awareness.setLocalStateField("editing", "n"));
        const agent = new (require("y-protocols/awareness").Awareness)(new Y.Doc());
        const { encodeAwarenessUpdate, applyAwarenessUpdate } = require("y-protocols/awareness");
        // The agent's state as the server sends it (`agent_peers.py`), with
        // the node its write removes named just before the write.
        await act(async () => {
            agent.setLocalState({
                user: {
                    participant_id: "agent-5f0c", user_id: null, name: "Dataflow Builder",
                    agent: {
                        attachmentId: "att-1", coord: "agent.curio.dataflow-builder@1", category: "canvas",
                        askedBy: { account: "7", name: "Ana" },
                    },
                },
                skills: [], editing: null, writes: null, pointer: null, carrying: null,
                removed: { nodes: ["n"], at: Date.now() },
            });
            applyAwarenessUpdate(provider.awareness, encodeAwarenessUpdate(agent, [agent.clientID]), provider);
        });
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "n");
            df.edges = [];
        });
        expect(canvasNode()).toBeUndefined();
        const [message] = mockShowToast.mock.calls.find(([text]) => /removed this node/.test(text)) ?? [];
        expect(message).toBe("Dataflow Builder (asked by Ana) removed this node while you were editing it.");
        agent.destroy();
    });
});

/** One person's tab of the dataflow: its canvas, bound to a doc of its own. */
interface Tab {
    held: DataflowDocProvider;
    api: FlowApi;
    code: ReturnType<typeof useCode>;
}

const TabBridge: React.FC<{ tab: Tab }> = ({ tab }) => {
    tab.api = useFlowContext();
    tab.code = useCode();
    return (
        <div style={{ width: 800, height: 600 }}>
            <ReactFlow nodes={tab.api.nodes} edges={tab.api.edges}
                onNodesChange={tab.api.onNodesChange} onEdgesChange={tab.api.onEdgesChange} />
        </div>
    );
};

/** *name*'s tab, opened on the doc the server holds (*room*): its first sync
 *  leaves the tab the same doc, item for item, so what one tab changes
 *  applies to the others. *extra*, given, is shown in the tab beside its
 *  canvas, as a drawer is. */
async function openTab(room: Y.Doc, name: string, extra?: React.ReactNode): Promise<Tab> {
    const held = new DataflowDocProvider(PROJECT, { canWrite: true });
    Y.applyUpdate(held.doc, Y.encodeStateAsUpdate(room), held);
    held.synced = true;
    held.awareness.setLocalStateField("user", { name });
    setCurrentProject(PROJECT, []);
    const binding: DocBinding = { provider: held, synced: true };
    const tab = { held } as Tab;
    render(
        <DataflowDocContext.Provider value={binding}>
            <ReactFlowProvider>
                <FlowProvider>
                    <TabBridge tab={tab} />
                    {extra}
                </FlowProvider>
            </ReactFlowProvider>
        </DataflowDocContext.Provider>,
    );
    await flush();
    act(() => {
        tab.code.loadTrill(spec());
    });
    await flush();
    await flush();
    return tab;
}

/** What *from* holds and *to*'s doc lacks, as the server relays it. */
async function relayDoc(from: Y.Doc, to: Tab) {
    await act(async () => {
        Y.applyUpdate(to.held.doc, Y.encodeStateAsUpdate(from, Y.encodeStateVector(to.held.doc)), to.held);
    });
    await flush();
}

/** *from*'s presence, as the server relays it to *to*. */
async function relayPresence(from: Tab, to: Tab) {
    const { encodeAwarenessUpdate, applyAwarenessUpdate } = require("y-protocols/awareness");
    await act(async () => {
        applyAwarenessUpdate(to.held.awareness,
            encodeAwarenessUpdate(from.held.awareness, [from.held.awareness.clientID]), to.held);
    });
    await flush();
}

describe("three people on one dataflow", () => {
    test("a removal names who removed the node, never a tab that only took the removal", async () => {
        const room = new Y.Doc();
        dataflowToDoc(spec().dataflow, room, "doc-1");
        const ana = await openTab(room, "Ana");
        const ben = await openTab(room, "Ben");
        const cleo = await openTab(room, "Cleo");
        const removals = () => mockShowToast.mock.calls.map(([text]) => text)
            .filter((text) => /removed this node/.test(text));
        try {
            act(() => ben.held.awareness.setLocalStateField("editing", "n"));

            // Ana removes the node Ben is editing. Her tab has not heard yet
            // that he is, so it goes at once.
            act(() => ana.api.applyRemoveChanges([{ type: "remove", id: "n" }]));
            await flush();
            expect(docToDataflow(ana.held.doc).nodes.map((n: any) => n.id)).toEqual(["m"]);

            // The server relays her change: Cleo's tab takes it, then Ben's,
            // which waits for the note that says who removed the node.
            await relayDoc(ana.held.doc, cleo);
            await relayDoc(ana.held.doc, ben);
            expect(cleo.api.nodes.map((n) => n.id)).toEqual(["m"]);
            expect(ben.api.nodes.map((n) => n.id)).toEqual(["m"]);
            expect(removals()).toEqual([]);

            // The notes travel apart from the doc's change: Cleo's presence
            // reaches Ben first, then Ana's.
            await relayPresence(cleo, ben);
            await relayPresence(ana, ben);
            expect(removals()).toEqual(["Ana removed this node while you were editing it."]);
        } finally {
            [ana, ben, cleo].forEach((tab) => tab.held.destroy());
            room.destroy();
        }
    });

    test("a version put back names who put it back, never a tab that only took it", async () => {
        const room = new Y.Doc();
        dataflowToDoc(spec().dataflow, room, "doc-1");
        const preview = { nodes: [], edges: [] };
        mockVersions.mockResolvedValue({
            versions: [
                { id: "p1", parent: null, at: 1_700_000_000_000, kind: "load", what: "", by: null, preview },
                { id: "p2", parent: "p1", at: 1_700_000_060_000, kind: "load", what: "Node added", by: null, preview },
            ],
            head: "p2", kept: true, canClear: false,
        });
        let answer: (value: { refused: string[]; removed: string[] }) => void = () => undefined;
        mockPutBack.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
        const ben = await openTab(room, "Ben");
        const cleo = await openTab(room, "Cleo");
        // Ana's tab, with its Provenance drawer open, binds last: the history
        // the drawer reads is hers.
        const ana = await openTab(room, "Ana", <DataflowProvenance />);
        const removals = () => mockShowToast.mock.calls.map(([text]) => text)
            .filter((text) => /removed this node/.test(text));
        try {
            act(() => ben.held.awareness.setLocalStateField("editing", "n"));

            // Ana puts back the empty version from her drawer.
            const version = await waitFor(() => {
                const shown = document.querySelector<HTMLElement>('[data-provenance-item="p1"]');
                expect(shown).not.toBeNull();
                return shown!;
            });
            fireEvent.click(version.querySelector("button")!);
            fireEvent.click(within(version).getByRole("button", { name: "Put this version on the canvas" }));
            await waitFor(() => expect(mockPutBack).toHaveBeenCalledWith(PROJECT, "p1"));

            // The server writes it: its change, which takes n out, reaches
            // every tab, and then it answers Ana's.
            const before = docToDataflow(room);
            const after = JSON.parse(JSON.stringify(before));
            after.nodes = after.nodes.filter((n: any) => n.id !== "n");
            after.edges = [];
            room.transact(() => applyDataflow(room, before, after));
            for (const tab of [ana, cleo, ben]) await relayDoc(room, tab);
            await act(async () => answer({ refused: [], removed: ["n"] }));
            await flush();
            expect(ben.api.nodes.map((n) => n.id)).toEqual(["m"]);
            expect(removals()).toEqual([]);

            // Cleo's presence reaches Ben first, then Ana's.
            await relayPresence(cleo, ben);
            await relayPresence(ana, ben);
            expect(removals()).toEqual(["Ana removed this node while you were editing it."]);
        } finally {
            [ana, ben, cleo].forEach((tab) => tab.held.destroy());
            room.destroy();
        }
    });
});

/** A removal takes the agents attached to what it removes along, and the dock
 *  lists the agents again once the server has it (`agentDockAfterRemovals.ts`). */
describe("a removal and the agents' dock", () => {
    /** Each time the dock asks for the agents again. */
    let asked: jest.Mock;

    beforeEach(() => {
        asked = jest.fn();
    });

    afterEach(() => {
        window.removeEventListener(AGENT_DOCK_REFRESH_EVENT, asked);
    });

    /** Open the dataflow on a doc whose socket the server has answered every
     *  message of, so the tab holds no change the server lacks. */
    async function openOnItsSocket(): Promise<{ held: DataflowDocProvider; socket: RoomSocket }> {
        const held = serverDoc(spec().dataflow);
        await open(held);
        const socket = new RoomSocket();
        act(() => held.attach(socket));
        await act(async () => socket.sent[0].ack?.({ ok: true, docId: "doc-1" }));
        await act(async () => socket.sent.slice(1).forEach(({ ack }) => ack?.({ ok: true })));
        await flush();
        expect(held.isKept()).toBe(true);
        window.addEventListener(AGENT_DOCK_REFRESH_EVENT, asked);
        return { held, socket };
    }

    test("this canvas's removal: the dock asks for the agents again once the server has it, not before", async () => {
        const { held, socket } = await openOnItsSocket();
        const before = socket.sent.length;

        act(() => api.applyReviewedRemovals(["m"], ["n-m"]));
        await flush();
        await flush();

        // The removal went to the server, which has not answered it yet: the
        // listing would still hold the agents of m and of its connection.
        expect(held.doc.getMap("nodes").has("m")).toBe(false);
        const removal = socket.sent.slice(before).filter(({ ack }) => ack);
        expect(removal.length).toBeGreaterThan(0);
        expect(asked).not.toHaveBeenCalled();

        await act(async () => removal.forEach(({ ack }) => ack?.({ ok: true })));
        await waitFor(() => expect(asked).toHaveBeenCalled());
        await flush();
        expect(asked).toHaveBeenCalledTimes(1);
    });

    test("another tab's removal of a node and its connection: this tab writes neither back", async () => {
        const { held } = await openOnItsSocket();
        const written: Uint8Array[] = [];
        const watch = (update: Uint8Array, origin: unknown) => {
            if (origin === CANVAS_ORIGIN) written.push(update);
        };
        held.doc.on("update", watch);
        try {
            await fromAnotherTab((df) => {
                df.nodes = df.nodes.filter((n: any) => n.id !== "m");
                df.edges = [];
            });
            await flush();
        } finally {
            held.doc.off("update", watch);
        }

        expect(canvasNode("m")).toBeUndefined();
        expect(api.edges).toEqual([]);
        // Written back, the server would take the connection out again and
        // tell this tab, which never drew it, that it was not kept.
        expect(held.doc.getMap("edges").has("n-m")).toBe(false);
        expect(written).toEqual([]);
        await waitFor(() => expect(asked).toHaveBeenCalled());
    });

    test("a drag's moves and drop, a selection and a new size ask the dock nothing; a removal asks once", async () => {
        const { socket } = await openOnItsSocket();
        const before = socket.sent.length;

        // Each change goes on as the canvas hands every node change on
        // (MainCanvas's handleNodesChange): to onNodesDelete, then onNodesChange.
        const handOn = (changes: Parameters<FlowApi["onNodesDelete"]>[0]) => act(() => {
            api.onNodesDelete(changes);
            api.onNodesChange(changes);
        });
        handOn([{ type: "select", id: "m", selected: true }]);
        handOn([{ type: "position", id: "m", position: { x: 620, y: 20 }, dragging: true }]);
        handOn([{ type: "position", id: "m", position: { x: 640, y: 40 }, dragging: true }]);
        handOn([{ type: "position", id: "m", position: { x: 640, y: 40 }, dragging: false }]);
        handOn([{ type: "dimensions", id: "m", dimensions: { width: 320, height: 240 } }]);
        await flush();
        await flush();
        // The server keeps what the drop wrote, so a dock that asked would ask now.
        await act(async () => socket.sent.slice(before).forEach(({ ack }) => ack?.({ ok: true })));
        await flush();
        await flush();
        expect(asked).not.toHaveBeenCalled();

        // A removal still asks, once the server has it.
        const removing = socket.sent.length;
        act(() => api.applyReviewedRemovals(["m"], ["n-m"]));
        await flush();
        await flush();
        await act(async () => socket.sent.slice(removing).forEach(({ ack }) => ack?.({ ok: true })));
        await waitFor(() => expect(asked).toHaveBeenCalled());
        await flush();
        expect(asked).toHaveBeenCalledTimes(1);
    });
});
