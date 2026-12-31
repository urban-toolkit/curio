/**
 * A person's delete says so, with Undo (`providers/flow/useUndoDelete.ts`).
 *
 * Undo puts back the version before the delete: the nodes with their
 * connections, the code the delete renumbered below them, their scenarios and
 * the results, with no run. On a canvas bound to the dataflow's doc it is one
 * change of the doc, of what the delete changed alone, which the server lists
 * as that version put back (`test_undo_of_a_delete.py`). On a canvas bound to
 * none, the browser's own history goes back to that version.
 *
 * Drives the REAL FlowProvider and its real load (`useCode().loadTrill`), as
 * dataflowDocBridge.test.tsx does, with a node that takes several inputs. The
 * canvas's two gestures are the header's (`applyRemoveChanges`) and the Delete
 * key, whose handlers are called here in the order React Flow calls them.
 */
import React from "react";
import { act, render } from "@testing-library/react";
import { Position, ReactFlow, ReactFlowProvider } from "reactflow";
import { faCircle } from "@fortawesome/free-solid-svg-icons";
import * as Y from "yjs";

class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
}
(global as any).ResizeObserver = ResizeObserverStub;
if (!(global as any).DOMMatrixReadOnly) {
    (global as any).DOMMatrixReadOnly = class { m22 = 1; constructor() {} };
}

const mockTakeDown = jest.fn();
const mockShowToast = jest.fn((..._shown: any[]) => mockTakeDown);
jest.mock("../../providers/ToastProvider", () => ({
    useToastContext: () => ({ showToast: mockShowToast }),
    useOptionalToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../hook/useVega", () => ({
    useVega: () => ({ handleCompileGrammar: jest.fn().mockResolvedValue(undefined) }),
}));
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

import FlowProvider, { useFlowContext } from "../../providers/FlowProvider";
import { foundOn } from "../../providers/flow/useUndoDelete";
import { useCode } from "../../hook/useCode";
import { markBound } from "../../providers/collab/boundTexts";
import { DataflowDocContext, type DocBinding } from "../../providers/collab/docContext";
import { DataflowDocProvider } from "../../providers/collab/docProvider";
import { applyDataflow, dataflowToDoc, docToDataflow, replaceText } from "../../providers/collab/docMapping";
import { registerNode } from "../../registry/nodeRegistry";
import { clearCurrentProject, setCurrentProject } from "../../registry/projectPackagesStore";
import type { NodeDescriptor } from "../../registry/types";
import { type NodeType, SupportedType } from "../../constants";
import { TrillGenerator } from "../../TrillGenerator";
import { noteCodeEdit } from "../../utils/references/codeEdits";
import { OUT_OF_DATE, runKeyOf } from "../../utils/references/runKeys";
import { bringsNothingNew } from "../../utils/restoredInput";
import { normalizeScenarios } from "../../utils/scenarios/scenarioModel";
import { normalizeScenarioSets } from "../../utils/scenarios/scenarioSets";

const PROJECT = "7c3e0f42-5b9a-4d0e-9c1f-2a8b6d4e1f30";
const PYTHON = "curio.builtin/python-computation@1";

/** The join's code as it loads, and as its person typed it since. */
const LOADED = "x = [!! input_0 !!]\ny = [!! input_1 !!]\n";
const TYPED = "# mine\nx = [!! input_0 !!]\ny = [!! input_1.area !!]\n";
/** The same once its first input is deleted. */
const renumbered = (code: string) => code.replace("input_0", "input_?").replace("input_1", "input_0");

beforeAll(() => {
    registerNode({
        id: PYTHON as NodeType,
        category: "computation",
        label: "Python Computation",
        icon: faCircle,
        inputPorts: [{ types: [SupportedType.DATAFRAME], cardinality: "[1,n]" }],
        outputPorts: [{ types: [SupportedType.DATAFRAME] }],
        editor: "code",
        inPalette: true,
        description: "",
        hasCode: true,
        hasWidgets: false,
        hasGrammar: false,
        adapter: {
            handles: [
                { id: "in", type: "target", position: Position.Left },
                { id: "out", type: "source", position: Position.Right },
            ],
            editor: { code: true, grammar: false, widgets: false },
            container: {},
            useNodeBehavior: () => ({}),
        },
    } as NodeDescriptor);
});

/** Parks and Trees feed Join, which feeds Map. A scenario holds Parks and
 *  Join, in a set with its context and outcomes, as the server keeps one. */
function spec() {
    const node = (id: string, title: string, x: number, content: string, more = {}) => ({
        id, type: PYTHON, x, y: 0, content, out: "DEFAULT", in: "DEFAULT", goal: "", title, saveOutputDataset: false, ...more,
    });
    const edge = (source: string, target: string, targetHandle: string) => ({
        id: `${source}-${target}`, source, target, sourceHandle: "out", targetHandle,
    });
    const nodes = [
        node("a", "Parks", 0, "return 1\n", { dashboardPinned: true }), node("b", "Trees", 300, "return 2\n"),
        node("t", "Join", 600, LOADED), node("u", "Map", 900, "return [!! input_0 !!]\n"),
    ];
    const edges = [edge("a", "t", "in"), edge("b", "t", "in_1"), edge("t", "u", "in")];
    const ids = nodes.map((one) => one.id);
    const { scenarios, sets } = normalizeScenarioSets(
        normalizeScenarios([{ id: "s", name: "Today", color: "#2b5c8a", nodes: ["a", "t"] }], ids), undefined, ids, edges, "Undone",
    );
    return {
        dataflow: {
            name: "Undone", task: "", timestamp: 1, provenance_id: "Undone", packages: ["curio.builtin@1"],
            nodes, edges, scenarios, scenarioSets: sets,
        },
    };
}

let api: ReturnType<typeof useFlowContext>;
let code: ReturnType<typeof useCode>;
let provider: DataflowDocProvider | null = null;
let releases: Array<() => void> = [];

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
    for (let i = 0; i < 3; i += 1) {
        await act(async () => {
            await Promise.resolve();
        });
    }
}

/** Open the dataflow, *bound* to its doc or to none. */
async function open(bound: boolean) {
    let binding: DocBinding | null = null;
    if (bound) {
        provider = new DataflowDocProvider(PROJECT, { canWrite: true });
        dataflowToDoc(spec().dataflow, provider.doc, "doc-1");
        provider.synced = true;
        binding = { provider, synced: true };
    }
    if (bound) setCurrentProject(PROJECT, []);
    else clearCurrentProject();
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
        code.loadTrill(spec());
    });
    await flush();
}

const node = (id: string) => api.nodes.find((n: any) => n.id === id) as any;
const handles = (target: string) => Object.fromEntries(
    api.edges.filter((e: any) => e.target === target).map((e: any) => [e.source, e.targetHandle]));
const reads = (id: string) => [node(id).data.input].flatMap((value: any) => value?.data ?? value).map((value: any) => value?.path);
const doc = () => docToDataflow(provider!.doc);
const docCode = (id: string) => doc().nodes.find((n: any) => n.id === id)?.content;

/** A node ran: its result, as its body keeps it on its data, and its output. */
async function ran(id: string, path = `result-${id}`) {
    await act(async () => {
        const { data } = node(id);
        data.output = { code: "success", content: `Saved to file: ${path}` };
        data.executedCode = runKeyOf(data.code, data.widgets, data.selections);
        api.applyNewOutput({ nodeId: id, output: { path, dataType: "dataframe" } } as any);
    });
    await flush();
}

async function allRan() {
    for (const id of ["a", "b", "t", "u"]) await ran(id);
}

/** An editor bound to the join's code on this tab, as y-monaco binds one: it
 *  takes each change of the text, which the node's data mirrors, and what is
 *  typed in it reaches the doc from it alone. */
function editorOfTheJoin() {
    const { doc: held } = provider!;
    const text = () => (held.getMap("nodes").get("t") as Y.Map<unknown>).get("content") as Y.Text;
    releases.push(markBound(held, "t"));
    const mirror = () => {
        node("t").data.code = text().toString();
        noteCodeEdit();
    };
    text().observe(mirror);
    return { type: (value: string) => act(() => held.transact(() => replaceText(text(), value), "editor")) };
}

/** The changes of the doc from now on, each counted once. */
function docChanges(): { count: number } {
    const seen = { count: 0 };
    provider!.doc.on("update", () => {
        seen.count += 1;
    });
    return seen;
}

const HEADER = "the node's Delete node tool";
const KEY = "the Delete key";

/** Delete *ids* with *gesture*. */
async function del(ids: string[], gesture = HEADER) {
    act(() => {
        const changes = ids.map((id) => ({ type: "remove" as const, id }));
        if (gesture === HEADER) {
            api.applyRemoveChanges(changes);
            return;
        }
        // MainCanvas's handlers, as React Flow calls them.
        const gone = api.edges.filter((e: any) => ids.includes(e.source) || ids.includes(e.target));
        if (gone.length > 0) {
            api.deletes!.begins();
            api.onEdgesDelete(gone);
            api.onEdgesChange(gone.map((e: any) => ({ type: "remove", id: e.id })) as any);
        }
        api.deletes!.takesOut(ids);
        api.onNodesDelete(changes);
        api.onNodesChange(changes);
    });
    await flush();
}

/** The delete's message, as it was last shown. */
const message = () => {
    const [text, variant, options] = mockShowToast.mock.calls[mockShowToast.mock.calls.length - 1] ?? [];
    return { text, variant, options };
};

async function undo() {
    act(() => message().options.action.onClick());
    await flush();
}

const statuses = () => Object.fromEntries(["a", "b", "t", "u"].map((id) => [id, api.nodeExecStatus[id]]));
const ALL_DONE = { a: "executed", b: "executed", t: "executed", u: "executed" };

afterEach(() => {
    releases.forEach((release) => release());
    releases = [];
    provider?.destroy();
    provider = null;
    jest.clearAllMocks();
});

describe("on a dataflow the server keeps", () => {
    test.each([HEADER, KEY])("%s takes a join's first input, and Undo puts back the version before", async (gesture) => {
        await open(true);
        await allRan();
        const before = doc();
        const changes = docChanges();

        await del(["a"], gesture);
        expect(changes.count).toBe(1);
        expect(docCode("t")).toBe(renumbered(LOADED));
        expect(handles("t")).toEqual({ b: "in" });
        expect(doc().scenarios[0].nodes).toEqual(["t"]);
        expect(api.nodeExecStatus.t).toBe("stale");
        expect(message()).toMatchObject({
            text: 'Deleted "Parks"', variant: "info", options: { stay: true, action: { label: "Undo" } },
        });
        expect(mockTakeDown).not.toHaveBeenCalled();

        await undo();
        expect(changes.count).toBe(2);
        expect(doc()).toEqual(before);
        expect(handles("t")).toEqual({ a: "in", b: "in_1" });
        expect(node("t").data.code).toBe(LOADED);
        // With no run: the node shows the result it had, the join holds both
        // of its inputs again, and every result still holds.
        expect(node("a").data.output).toMatchObject({ code: "success", content: "Saved to file: result-a" });
        expect(reads("t")).toEqual(["result-a", "result-b"]);
        expect(statuses()).toEqual(ALL_DONE);
        expect(node("a").data.dashboardPinned).toBe(true);
        expect(api.scenarios[0].nodes).toEqual(["a", "t"]);
    });

    test.each([HEADER, KEY])("what was typed in the join is renumbered in the delete's one change (%s), and comes back", async (gesture) => {
        await open(true);
        await editorOfTheJoin().type(TYPED);
        await flush();
        await allRan();
        expect(docCode("t")).toBe(TYPED);
        const before = doc();
        const changes = docChanges();

        await del(["a"], gesture);
        expect([changes.count, docCode("t")]).toEqual([1, renumbered(TYPED)]);

        await undo();
        expect(changes.count).toBe(2);
        expect(doc()).toEqual(before);
        expect(statuses()).toEqual(ALL_DONE);
    });

    test("the same input deleted again after its Undo is one change again, which Undo takes back again", async () => {
        await open(true);
        await editorOfTheJoin().type(TYPED);
        await flush();
        await allRan();
        const before = doc();
        await del(["a"]);
        await undo();
        const changes = docChanges();

        await del(["a"]);
        expect([changes.count, docCode("t")]).toEqual([1, renumbered(TYPED)]);
        expect(mockTakeDown).not.toHaveBeenCalled();

        await undo();
        expect(doc()).toEqual(before);
        expect(statuses()).toEqual(ALL_DONE);
    });

    test("two nodes deleted together come back together", async () => {
        await open(true);
        await allRan();
        const before = doc();
        await del(["a", "b"]);
        expect(message().text).toBe("Deleted 2 nodes");
        expect(doc().nodes.map((n: any) => n.id)).toEqual(["t", "u"]);
        await undo();
        expect(doc()).toEqual(before);
        expect(reads("t")).toEqual(["result-a", "result-b"]);
        expect(statuses()).toEqual(ALL_DONE);
    });

    /** Another tab's change of the dataflow, as the server relays it. */
    async function fromAnotherTab(change: (dataflow: any) => void) {
        const was = doc();
        const now = JSON.parse(JSON.stringify(was));
        change(now);
        await act(async () => {
            provider!.doc.transact(() => applyDataflow(provider!.doc, was, now), provider);
        });
        await flush();
    }

    test("another tab's change takes the message away, and nothing of it is undone", async () => {
        await open(true);
        await del(["a"]);
        const { options } = message();
        await fromAnotherTab((df) => {
            df.nodes.find((n: any) => n.id === "u").x = 1234;
        });
        expect(mockTakeDown).toHaveBeenCalledTimes(1);
        const now = doc();
        act(() => options.action.onClick());
        await flush();
        expect(doc()).toEqual(now);
    });

    /** Another tab's change that reaches this one right after the header's
     *  delete of *id*, before the canvas has drawn it, let alone sent it. */
    async function delAsAnotherTabChanges(id: string, change: (dataflow: any) => void) {
        const was = doc();
        const theirs = JSON.parse(JSON.stringify(was));
        change(theirs);
        act(() => {
            api.applyRemoveChanges([{ type: "remove" as const, id }]);
            provider!.doc.transact(() => applyDataflow(provider!.doc, was, theirs), provider);
        });
        await flush();
        return theirs;
    }

    test("what another tab changed as the node left is not the delete's, so Undo leaves it", async () => {
        await open(true);
        const theirs = await delAsAnotherTabChanges("a", (df) => {
            df.nodes.find((n: any) => n.id === "u").x = 1234;
            df.nodes.find((n: any) => n.id === "b").content = "return 22\n";
        });
        expect(doc().nodes.map((n: any) => n.id)).toEqual(["b", "t", "u"]);
        expect([message().text, mockTakeDown.mock.calls.length]).toEqual(['Deleted "Parks"', 0]);
        await undo();
        expect(doc()).toEqual(theirs);
    });

    test("a node another tab took out first offers no Undo here", async () => {
        await open(true);
        const theirs = await delAsAnotherTabChanges("a", (df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "a");
            df.edges = df.edges.filter((e: any) => e.source !== "a");
            df.nodes.find((n: any) => n.id === "t").content = renumbered(LOADED);
        });
        expect(doc().nodes).toEqual(theirs.nodes);
        expect(mockShowToast).not.toHaveBeenCalled();
        await del(["u"]);
        expect(mockShowToast.mock.calls.map(([text]) => text)).toEqual(['Deleted "Map"']);
    });

    test("so does this tab's next change, such as another delete, which has a message of its own", async () => {
        await open(true);
        await del(["a"]);
        await del(["b"]);
        expect(mockTakeDown).toHaveBeenCalledTimes(1);
        expect(message().text).toBe('Deleted "Trees"');
        await undo();
        expect(api.nodes.map((n: any) => n.id).sort()).toEqual(["b", "t", "u"]);
    });

    test("a run, a selection a view writes by itself and a file's timestamp leave it", async () => {
        await open(true);
        const before = doc();
        await del(["a"]);
        await ran("t", "result-t-again");
        await fromAnotherTab((df) => {
            df.nodes.find((n: any) => n.id === "u").metadata = { selections: [{ name: "picked", node: "t", column: "id", ids: [1] }] };
            df.timestamp = 2;
        });
        expect(mockTakeDown).not.toHaveBeenCalled();
        await undo();
        expect(doc().edges).toEqual(before.edges);
        // What the join made of the one input it had is not what it makes of two.
        expect(api.nodeExecStatus.t).toBe("stale");
        expect(node("t").data.output.content).toBe("Saved to file: result-t-again");
    });

    test("what an Undo or another tab's connection hands over is only shown here: no run of the node it reaches", async () => {
        await open(true);
        await allRan();
        const [ofJoin, ofMap] = [node("t").data.input, node("u").data.input];
        expect(bringsNothingNew(ofJoin, undefined)).toBe(false);
        await del(["a"]);
        await undo();
        expect(reads("t")).toEqual(["result-a", "result-b"]);
        expect(node("t").data.input).not.toBe(ofJoin);
        expect(bringsNothingNew(node("t").data.input, undefined)).toBe(true);

        await fromAnotherTab((df) => {
            df.edges.push({ id: "b-u", source: "b", target: "u", sourceHandle: "out", targetHandle: "in_1" });
        });
        expect(reads("u")).toEqual(["result-t", "result-b"]);
        expect(bringsNothingNew(node("u").data.input, ofMap)).toBe(true);
        await ran("b", "result-b-again");
        expect(bringsNothingNew(node("u").data.input, ofMap)).toBe(false);
    });

    test("a node edited since it ran comes back out of date, with the result it had", async () => {
        await open(true);
        await allRan();
        await fromAnotherTab((df) => {
            df.nodes.find((n: any) => n.id === "a").content = "return 5\n";
        });
        expect(api.nodeExecStatus.a).toBe("stale");
        await del(["a"]);
        await undo();
        expect(docCode("a")).toBe("return 5\n");
        // Marked as a load marks one something changed since. With no mark, a
        // node that mounts would report it as what its code made (useNodeState).
        expect(node("a").data.output).toEqual({ code: "success", content: "Saved to file: result-a", runKey: OUT_OF_DATE });
        expect(statuses()).toEqual({ ...ALL_DONE, a: "stale" });
    });

    test("a node whose run failed comes back with its error, which it does not report again", async () => {
        await open(true);
        node("a").data.output = { code: "error", content: "no such file" };
        await del(["a"]);
        await undo();
        expect(node("a").data.output).toEqual({ code: "error", content: "no such file", runKey: OUT_OF_DATE });
        expect(api.nodeExecStatus.a).toBeUndefined();
    });

    test("a node deleted while it ran comes back as one that has yet to run", async () => {
        await open(true);
        node("a").data.output = { code: "exec", content: "" };
        await del(["a"]);
        await undo();
        expect(node("a").data.output).toBeUndefined();
        expect(api.nodeExecStatus.a).toBeUndefined();
    });

    test("a version someone puts back shows the results this canvas had for its nodes", async () => {
        await open(true);
        await allRan();
        const before = doc();
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "a");
            df.edges = df.edges.filter((e: any) => e.source !== "a");
        });
        expect(mockShowToast).not.toHaveBeenCalled();
        await fromAnotherTab((df) => Object.assign(df, JSON.parse(JSON.stringify(before))));
        expect(node("a").data.output).toMatchObject({ code: "success", content: "Saved to file: result-a" });
        expect(reads("t")).toEqual(["result-a", "result-b"]);
        expect(statuses()).toEqual(ALL_DONE);
    });

    test("a node that comes back with other code shows its last result as out of date", async () => {
        await open(true);
        await allRan();
        const before = doc();
        await fromAnotherTab((df) => {
            df.nodes = df.nodes.filter((n: any) => n.id !== "b");
            df.edges = df.edges.filter((e: any) => e.source !== "b");
        });
        await fromAnotherTab((df) => {
            Object.assign(df, JSON.parse(JSON.stringify(before)));
            df.nodes.find((n: any) => n.id === "b").content = "return 3\n";
        });
        expect(node("b").data.output.content).toBe("Saved to file: result-b");
        // As when its code is edited in place, which marks no node below it.
        expect(statuses()).toEqual({ ...ALL_DONE, b: "stale" });
    });
});

describe("on a dataflow saved since the delete", () => {
    test("Undo changes what the delete changed, and nothing of what only the server writes", () => {
        const kept = { id: "b", type: PYTHON, x: 0, content: "return 2\n" };
        const gone = { id: "a", type: PYTHON, x: 9, content: "return 1\n" };
        const join = { id: "t", type: PYTHON, x: 5, content: LOADED };
        const before = { name: "D", nodes: [gone, { ...kept, goal: "" }, join], edges: [{ id: "a-t" }, { id: "b-t", targetHandle: "in_1" }] };
        const left = { name: "D", nodes: [{ ...kept, goal: "" }, { ...join, content: renumbered(LOADED) }], edges: [{ id: "b-t", targetHandle: "in" }] };
        // As the server holds it: no goal on Trees, and lists of its own.
        const now = {
            name: "D", timestamp: 7, packages: ["curio.builtin@1"], datasets: [{ datasetId: "data.utk.parks" }],
            nodes: [kept, left.nodes[1]], edges: left.edges,
        };
        expect(foundOn(now, before, left)).toEqual({
            name: "D", timestamp: 7, packages: now.packages, datasets: now.datasets,
            nodes: [gone, kept, join], edges: before.edges,
        });
    });
});

describe("on a dataflow not saved yet", () => {
    test.each([HEADER, KEY])("%s, then Undo: the canvas as it was, and its history on the version before", async (gesture) => {
        await open(false);
        await allRan();
        // Typed, and moved: neither makes a version here.
        node("t").data.code = TYPED;
        node("t").data.executedCode = runKeyOf(TYPED, undefined, undefined);
        act(() => {
            noteCodeEdit();
            api.onNodesChange([{ type: "position", id: "b", position: { x: 333, y: 44 }, dragging: false }]);
        });
        await flush();
        const version = TrillGenerator.latestTrill;
        expect(version).not.toBe("");

        await del(["a"], gesture);
        expect(node("t").data.code).toBe(renumbered(TYPED));
        const versions = TrillGenerator.provenanceJSON.nodes.length;
        expect(TrillGenerator.latestTrill).not.toBe(version);

        await undo();
        expect(api.nodes.map((n: any) => n.id).sort()).toEqual(["a", "b", "t", "u"]);
        expect(handles("t")).toEqual({ a: "in", b: "in_1" });
        expect([node("t").data.code, node("t").data.defaultCode]).toEqual([TYPED, TYPED]);
        expect(node("b").position).toEqual({ x: 333, y: 44 });
        expect(reads("t")).toEqual(["result-a", "result-b"]);
        expect(node("a").data.output).toMatchObject({ code: "success", content: "Saved to file: result-a" });
        expect(statuses()).toEqual(ALL_DONE);
        expect(api.scenarios[0].nodes).toEqual(["a", "t"]);
        // The versions the delete made stay, as a branch, and the next change
        // is made from the one before.
        expect(TrillGenerator.latestTrill).toBe(version);
        expect(TrillGenerator.provenanceJSON.nodes).toHaveLength(versions);
        await del(["u"]);
        const { edges } = TrillGenerator.provenanceJSON;
        expect(edges.filter((e: any) => e.source === version)).toHaveLength(2);
    });

    test("the header's delete leaves it Unsaved, as the Delete key does", async () => {
        await open(false);
        expect(api.projectDirty).toBe(false);
        await del(["u"]);
        expect(api.projectDirty).toBe(true);
    });

    test("what is typed next takes the message away", async () => {
        await open(false);
        await del(["a"]);
        expect(mockTakeDown).not.toHaveBeenCalled();
        node("u").data.code = "return 9\n";
        act(() => noteCodeEdit());
        expect(mockTakeDown).toHaveBeenCalledTimes(1);
    });

    test("clearing the canvas and another dataflow's load say nothing of a delete, and take its message away", async () => {
        await open(false);
        await del(["a"]);
        act(() => api.cleanCanvas());
        await flush();
        expect(mockTakeDown).toHaveBeenCalledTimes(1);
        act(() => {
            code.loadTrill(spec());
        });
        await flush();
        expect(mockShowToast).toHaveBeenCalledTimes(1);
    });
});
