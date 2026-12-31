/**
 * The canvas and the dataflow's Yjs doc, kept in step both ways.
 *
 * **One apply path.** Every change the doc takes reaches the canvas through
 * the doc's observers, whoever made it: someone else's tab, the server, this
 * tab's Ctrl+Z in an editor, this tab's typing. The observers skip only the
 * changes this tab's canvas wrote itself (`CANVAS_ORIGIN`), which the canvas
 * holds already. A node is built as a load builds it (`hook/codeNodes.ts`),
 * an edge is connected as a load connects it (`onConnect`), and a removal
 * goes through the canvas's own removal, so a change from the doc looks on
 * the canvas exactly as the same change made here.
 *
 * **The canvas to the doc.** After each commit (a layout effect, so no
 * message from the server lands between a commit and its write), the canvas
 * is serialized as a save serializes it (`TrillGenerator.generateTrill`, node
 * by node, a node that did not change keeping its last Trill), and what
 * changed since the last commit is written as one transaction
 * (`applyDataflow`): what the doc changed meanwhile stays where the change
 * leaves it alone, and nothing is written where the doc holds the value
 * already. Nor is anything written back that the canvas took from the doc,
 * whoever wrote it there: a node, a connection or a field the doc brings is
 * the writer's base as the canvas built it, once the canvas shows it
 * (`foldTaken`), with what the canvas made of it (a setting it gives every
 * node, a connection's default handles, an empty goal for one the doc no
 * longer holds), so the writer writes only what this tab changed. The
 * sections the server owns are never written from here:
 * `packages`, `datasets`, and the `timestamp` and `provenance_id` a save
 * stamps. Nor is what a node's editor holds: its code reaches the doc from
 * the editor (`useYMonacoBinding`), and from here only as a writer sets it
 * (`defaultCode`). A change the canvas makes in place, with no new node (a
 * widget's value), is written when its maker says so (`noteNodeData`).
 *
 * **Places.** A node being dragged, here or in another tab, is written at the
 * drop: its place is one value. While someone drags, the others see the drag
 * live through awareness (`collab/presence.ts`), which writes nothing.
 *
 * **Binding.** The canvas binds once the doc's first sync is done and the
 * canvas holds the dataflow it loaded: what the doc changed since that load
 * (someone typing meanwhile) then reaches the canvas, what the canvas changed
 * since (before the doc's first sync, or after the canvas was sent to make a
 * new dataflow) goes into the doc, and from then on every change goes both
 * ways. No tab saves a dataflow it is bound to. Opening a dataflow writes nothing into the doc: what
 * a load itself makes of a node (a place out of another's way, a default
 * setting) stays on the canvas, as what the canvas makes of anything the doc
 * brings later does. A tab that watches never writes.
 *
 * **A node removed while this tab edits its code** is taken off with a
 * message naming who removed it and **Put it back**, which adds it again with
 * this tab's code and the connections whose other end remains.
 *
 * **The history.** While the canvas is bound, the server keeps the
 * dataflow's history (`providers/history/serverHistory.ts`), and nothing is
 * recorded on this tab.
 */
import React, { useCallback, useEffect, useLayoutEffect, useRef } from "react";
import type { Edge, Node, NodeChange, ReactFlowInstance } from "reactflow";
import * as Y from "yjs";

import { TrillGenerator } from "../../TrillGenerator";
import { buildCodeNode, canvasEdgeFromTrill, nodeMetaFromTrill, type CodeNodeRuntime } from "../../hook/codeNodes";
import { pythonInterpreter, jsInterpreter } from "../../hook/useCode";
import { normalizeScenarios, type Scenario, type ScenarioSet } from "../../utils/scenarios/scenarioModel";
import { normalizeScenarioSets } from "../../utils/scenarios/scenarioSets";
import type { HandCategories } from "../../utils/dataflowCategories";
import { CANVAS_ORIGIN, type DocBinding } from "../collab/docContext";
import type { DataflowDocProvider } from "../collab/docProvider";
import { serverHistory, setServerHistory, type ServerHistory } from "../history/serverHistory";
import {
    applyDataflow,
    dataflowToDoc,
    decode,
    docToDataflow,
    edgeOut,
    nodeOut,
    owned,
    same,
    CONTENT,
    EDGE_ID,
    MISSING,
    NODE_ID,
} from "../collab/docMapping";
import { isBound } from "../collab/boundTexts";
import { editorsOf, noteRemoval, remoteDrags, removerOf, setDrag, type DragState } from "../collab/presence";
import { widgetsChangeOutput } from "../../utils/nodeSettingsWriters";
import type { IOutput, IPropagation, OutputOptions } from "./flowTypes";
import { textOf } from "./followedOnCanvas";

type Fields = Record<string, any>;

/** How long a node another tab dropped waits for its place before it goes
 *  back to the doc's. */
const DROP_WAIT_MS = 2000;
/** How long a removal waits for the remover's note, to name who removed it. */
const REMOVER_WAIT_MS = 1000;
/** How often this tab's drag is told the others. */
const DRAG_EVERY_MS = 50;
/** How long File > Save waits for a canvas to bind before it says the server
 *  cannot be reached, as long as a wait for the server to keep a change. */
const BIND_WAIT_MS = 10000;

/** What a node's Trill field becomes on the canvas: the node data a load
 *  builds from it (`codeNodes.ts`); `position` is the node's place. */
export const NODE_FIELD_DATA: Record<string, readonly string[]> = {
    type: ["nodeType"],
    x: ["position"],
    y: ["position"],
    width: ["nodeWidth"],
    height: ["nodeHeight"],
    minimized: ["minimized"],
    minimizedWidth: ["minimizedWidth"],
    minimizedHeight: ["minimizedHeight"],
    dashboardPinned: ["dashboardPinned"],
    dashboardX: ["dashboardX"],
    dashboardY: ["dashboardY"],
    dashboardWidth: ["dashboardWidth"],
    dashboardHeight: ["dashboardHeight"],
    saveOutputDataset: ["saveOutputDataset"],
    content: ["code", "defaultCode"],
    out: ["out"],
    in: ["in"],
    goal: ["goal"],
    title: ["title"],
    warnings: ["warnings"],
};

/** The same for each of a node's `metadata` settings. */
export const METADATA_FIELD_DATA: Record<string, readonly string[]> = {
    keywords: ["keywords"],
    datasetRefs: ["datasetRefs"],
    datasetSource: ["datasetSource"],
    datasetWidgets: ["datasetWidgets"],
    modelRefs: ["modelRefs"],
    appearance: ["appearance"],
    simpleVis: ["simpleVis"],
    packageTemplateConfig: ["packageTemplateConfig"],
    dataPool: ["dataPool"],
    widgets: ["widgets"],
    copiedFrom: ["copiedFrom"],
    selections: ["selections"],
    sharedSelections: ["sharedSelections"],
};

/** The fields whose change leaves a node out of date: its widgets only when
 *  its code or spec reads them (`widgetsChangeOutput`), not a Simple View's
 *  Time column, which its body alone reads. */
const STALE_WHEN_CHANGED = new Set(["content", "widgets", "selections", "datasetRefs", "modelRefs", "datasetSource"]);

/** What a node's Trill is taken from that the canvas changes in place, with
 *  no new node: its widgets and selection tags (`NodeEditor`), and its code
 *  as a writer sets it (`useGraphEdits`' rewrite of its input chips). */
interface NodeDataKeys {
    defaultCode: unknown;
    widgets: unknown;
    selections: unknown;
}

interface CachedTrill extends NodeDataKeys {
    node: Node;
    trill: Fields;
}

function nodeDataKeys(node: Node): NodeDataKeys {
    const data = node.data ?? {};
    return { defaultCode: data.defaultCode, widgets: data.widgets, selections: data.selections };
}

/** Whether *node* still holds what its cached Trill was taken from. */
function sameNodeData(cached: CachedTrill, node: Node): boolean {
    const now = nodeDataKeys(node);
    return cached.node === node && cached.defaultCode === now.defaultCode
        && cached.widgets === now.widgets && cached.selections === now.selections;
}

/** The Trill fields the doc changed in one node, and the canvas data keys
 *  they touch. */
export function changedNodeData(was: Fields, now: Fields): { keys: Set<string>; trill: Set<string> } {
    const keys = new Set<string>();
    const trill = new Set<string>();
    for (const name of new Set([...Object.keys(was), ...Object.keys(now)])) {
        if (name === NODE_ID) continue;
        if (name === "metadata") {
            const before = (was.metadata ?? {}) as Fields;
            const after = (now.metadata ?? {}) as Fields;
            for (const setting of new Set([...Object.keys(before), ...Object.keys(after)])) {
                if (same(before[setting] ?? null, after[setting] ?? null)) continue;
                trill.add(setting);
                for (const key of METADATA_FIELD_DATA[setting] ?? []) keys.add(key);
            }
            continue;
        }
        if (same(was[name] ?? null, now[name] ?? null)) continue;
        trill.add(name);
        for (const key of NODE_FIELD_DATA[name] ?? []) keys.add(key);
    }
    return { keys, trill };
}

/** The Trill of one canvas node, as a save writes it. */
export function trillNodeOf(node: Node): Fields {
    return TrillGenerator.generateTrill([node], [], "").dataflow.nodes[0];
}

/** The Trill the writer takes of one canvas node: as a save writes it, its
 *  code only as a writer set it (`defaultCode`: a load, a drop, an agent, a
 *  rewrite). A node's code reaches the doc from its editor, typed in it or
 *  written into it (y-monaco), or from such a writer. `data.code` is the
 *  editor's own mirror of what it holds, which lags behind the doc and starts
 *  as "" or "{}" while the editor mounts: it is never written from here. */
function writerTrillOf(node: Node): Fields {
    const trill = trillNodeOf(node);
    const content = node.data?.defaultCode;
    if (typeof content === "string" && content !== "") trill.content = content;
    else delete trill.content;
    return trill;
}

/** The Trill of the canvas's edges, as a save writes them. */
export function trillEdgesOf(edges: Edge[]): Fields[] {
    return TrillGenerator.generateTrill([], edges, "").dataflow.edges;
}

/** *dataflow* as the doc holds it: what a doc built from it reads back. */
export function normalizedDataflow(dataflow: Fields): Fields {
    const doc = new Y.Doc();
    try {
        dataflowToDoc(owned(dataflow), doc, "normalized");
        return docToDataflow(doc);
    } finally {
        doc.destroy();
    }
}

/** The writer's *base* without the connections *doc* holds to a node it no
 *  longer holds. Such a connection points nowhere: the canvas stops drawing
 *  it, and the server takes it out and tells whoever drew it
 *  (`dataflow_docs._drop_dangling_connections`). So the writer never writes
 *  its take-out, which, sent in one update with the connection, as a tab that
 *  reconnects sends its changes, would hide it from the server. One the doc
 *  took out already stays in *base*, so it stays out (`applyDataflow`): a
 *  bind's first write still finds it on the canvas when the load was read
 *  before someone removed its node, and this tab never drew it. A node this
 *  tab removes is still in the doc when its write starts, so its connections
 *  go with it. */
function withoutDangling(base: Fields, doc: Y.Doc): Fields {
    if (!Array.isArray(base.edges)) return base;
    const nodes = doc.getMap("nodes");
    const docEdges = doc.getMap("edges");
    const edges = (base.edges as Fields[]).filter((e) => !docEdges.has(e[EDGE_ID] as string)
        || (nodes.has(e.source as string) && nodes.has(e.target as string)));
    return edges.length === base.edges.length ? base : { ...base, edges };
}

/** The writer's *base* holding, for each code the canvas rewrote since the
 *  last write (*taken*, the mark of each node's last one), the code it was
 *  rewritten from (`writtenCode`'s *over*), where *doc* holds that code still.
 *  What a person typed reaches the doc from the editor, so the base holds a
 *  node's code as something last wrote it, and the doc would keep the typed
 *  code, or, after an Undo, see no change in the same rewrite made again. So
 *  the rewrite goes in with the change that made it, as the names below a
 *  deleted input do, and not from the editor after it. */
function overRewritten(base: Fields, nodes: Node[], doc: Y.Doc, taken: Map<string, number>): Fields {
    const over = new Map<string, string>();
    for (const { id, data } of nodes) {
        if (!data?.codeOver || data.codeOver.code !== data.defaultCode || taken.get(id) === data.codeWrite) continue;
        taken.set(id, data.codeWrite);
        const held = doc.getMap("nodes").get(id);
        if (held !== undefined && (nodeOut(id, held) as Fields)[CONTENT] === data.codeOver.over) over.set(id, data.codeOver.over);
    }
    if (over.size === 0 || !Array.isArray(base.nodes)) return base;
    return {
        ...base,
        nodes: (base.nodes as Fields[]).map((node) => {
            const id = node[NODE_ID] as string;
            return over.has(id) ? { ...node, [CONTENT]: over.get(id) } : node;
        }),
    };
}

/** What the canvas took of one node from the doc, as it built it, that the
 *  writer's base does not hold yet (`foldTaken`): each Trill field and each
 *  metadata setting it took, `MISSING` for one it leaves out. */
interface TakenNode {
    /** The canvas did not hold the node, or held it as another type: it takes
     *  all of it, once it holds it as the doc's type. */
    whole: boolean;
    fields: Map<string, unknown>;
    metadata: Map<string, unknown>;
}

/** What the canvas took from the doc, as it built it, until the writer's
 *  base holds it: nodes and connections by id, and the dataflow's own
 *  fields. */
interface Taken {
    nodes: Map<string, TakenNode>;
    edges: Map<string, unknown>;
    fields: Map<string, unknown>;
}

function nothingTaken(): Taken {
    return { nodes: new Map(), edges: new Map(), fields: new Map() };
}

/** *source*'s *name*, `MISSING` when it holds none. */
function valueAt(source: unknown, name: string): unknown {
    return source && typeof source === "object" && !Array.isArray(source)
        && Object.prototype.hasOwnProperty.call(source, name) && (source as Fields)[name] !== undefined
        ? (source as Fields)[name]
        : MISSING;
}

/** A node the canvas takes whole, as its Trill *trill* says. */
function takenWhole(trill: Fields): TakenNode {
    const fields = new Map<string, unknown>();
    for (const [name, value] of Object.entries(trill)) {
        if (name !== NODE_ID && name !== "metadata" && value !== undefined) fields.set(name, value);
    }
    const metadata = new Map<string, unknown>();
    if (trill.metadata && typeof trill.metadata === "object") {
        for (const [name, value] of Object.entries(trill.metadata as Fields)) {
            if (value !== undefined) metadata.set(name, value);
        }
    }
    return { whole: true, fields, metadata };
}

/** Note in *taken* what the canvas takes of the node *id* from the doc, as
 *  it builds it (*built*, its Trill): each field and metadata setting the
 *  doc changed (*changed*) whose canvas data the canvas sets (*sets*). A node
 *  the canvas has not drawn yet it takes whole, as the doc now holds it. */
function noteTakenNode(taken: Taken, id: string, built: Fields, changed: Set<string>,
                       sets: (key: string) => boolean): void {
    const held = taken.nodes.get(id);
    if (held?.whole) {
        taken.nodes.set(id, takenWhole(built));
        return;
    }
    const took = held ?? { whole: false, fields: new Map<string, unknown>(), metadata: new Map<string, unknown>() };
    for (const name of changed) {
        const setting = Object.prototype.hasOwnProperty.call(METADATA_FIELD_DATA, name);
        const keys = setting ? METADATA_FIELD_DATA[name]
            : Object.prototype.hasOwnProperty.call(NODE_FIELD_DATA, name) ? NODE_FIELD_DATA[name] : undefined;
        if (!keys || !keys.some(sets)) continue;
        if (setting) took.metadata.set(name, valueAt(built.metadata, name));
        else took.fields.set(name, valueAt(built, name));
    }
    if (took.fields.size || took.metadata.size) taken.nodes.set(id, took);
}

/** Each value in *taken* that *shown*, what the canvas shows now, holds as
 *  the canvas built it goes into *into*, the writer's base, and is taken no
 *  more. One the canvas shows otherwise while *was*, the base before, holds
 *  another is the canvas's own change, which the writer writes: it is taken
 *  no more either. One the canvas shows as *was* still is not on the canvas
 *  yet, and waits. */
function foldValues(taken: Map<string, unknown>, into: Fields, shown: unknown, was: unknown): void {
    for (const [name, built] of Array.from(taken)) {
        const now = valueAt(shown, name);
        if (same(now, built)) {
            if (built === MISSING) delete into[name];
            else into[name] = built;
            taken.delete(name);
        } else if (!same(now, valueAt(was, name))) {
            taken.delete(name);
        }
    }
}

/** The writer's *base* holding what the canvas took from the doc (*taken*)
 *  and shows in *target*, the canvas as the writer takes it now, each as the
 *  canvas built it: what the doc brought, and what the canvas made of it (a
 *  setting it gives every node, a connection's default handles, an empty
 *  goal for one the doc no longer holds), so the writer writes none of it
 *  back, whoever wrote it. A node, or a connection, the base did not hold
 *  enters it in the canvas's order once the canvas holds it, a node as the
 *  doc's type. */
function foldTaken(base: Fields, target: Fields, taken: Taken): Fields {
    if (!taken.nodes.size && !taken.edges.size && !taken.fields.size) return base;
    const out: Fields = { ...base };
    if (taken.nodes.size && Array.isArray(base.nodes) && Array.isArray(target.nodes)) {
        const shownNodes = new Map((target.nodes as Fields[]).map((node) => [node[NODE_ID] as string, node]));
        const nodes = [...(base.nodes as Fields[])];
        const at = new Map(nodes.map((node, index) => [node[NODE_ID] as string, index]));
        const arrived = new Map<string, Fields>();
        for (const [id, took] of Array.from(taken.nodes)) {
            const shown = shownNodes.get(id);
            if (!shown) {
                // A node that left the canvas takes nothing more; one not drawn yet waits.
                if (!took.whole) taken.nodes.delete(id);
                continue;
            }
            if (took.whole && !same(valueAt(shown, "type"), took.fields.get("type") ?? MISSING)) continue;
            const was = took.whole ? undefined : nodes[at.get(id) ?? -1];
            const next: Fields = was ? { ...was } : { [NODE_ID]: id };
            foldValues(took.fields, next, shown, was);
            if (took.metadata.size) {
                const settings: Fields = { ...((next.metadata as Fields | undefined) ?? {}) };
                foldValues(took.metadata, settings, shown.metadata, was?.metadata);
                next.metadata = settings;
            }
            took.whole = false;
            if (!took.fields.size && !took.metadata.size) taken.nodes.delete(id);
            if (at.has(id)) nodes[at.get(id)!] = next;
            else arrived.set(id, next);
        }
        for (const node of target.nodes as Fields[]) {
            const next = arrived.get(node[NODE_ID] as string);
            if (next) nodes.push(next);
        }
        out.nodes = nodes;
    }
    if (taken.edges.size && Array.isArray(base.edges) && Array.isArray(target.edges)) {
        const shownEdges = new Map((target.edges as Fields[]).map((edge) => [edge[EDGE_ID] as string, edge]));
        const edges = [...(base.edges as Fields[])];
        const at = new Map(edges.map((edge, index) => [edge[EDGE_ID] as string, index]));
        const arrived = new Map<string, Fields>();
        for (const [id, built] of Array.from(taken.edges)) {
            const shown = shownEdges.get(id) ?? MISSING;
            if (same(shown, built)) {
                taken.edges.delete(id);
                if (at.has(id)) edges[at.get(id)!] = built as Fields;
                else arrived.set(id, built as Fields);
            } else if (!same(shown, at.has(id) ? edges[at.get(id)!] : MISSING)) {
                taken.edges.delete(id);
            }
        }
        for (const edge of target.edges as Fields[]) {
            const next = arrived.get(edge[EDGE_ID] as string);
            if (next) edges.push(next);
        }
        out.edges = edges;
    }
    foldValues(taken.fields, out, target, base);
    return out;
}

/** Whether *a* and *b* join the same two handles, which React Flow's
 *  `addEdge` holds one connection between. */
function sameHandles(a: Edge, b: Edge): boolean {
    return a.source === b.source && a.target === b.target
        && (a.sourceHandle === b.sourceHandle || (!a.sourceHandle && !b.sourceHandle))
        && (a.targetHandle === b.targetHandle || (!a.targetHandle && !b.targetHandle));
}

/** The doc's Trill, its nodes and edges by id. */
interface DocState {
    nodes: Map<string, Fields>;
    edges: Map<string, Fields>;
    fields: Fields;
}

function docStateOf(dataflow: Fields): DocState {
    const nodes = new Map<string, Fields>();
    const edges = new Map<string, Fields>();
    const fields: Fields = {};
    for (const [name, value] of Object.entries(dataflow)) {
        if (name === "nodes" && Array.isArray(value)) {
            for (const node of value) if (node && typeof node[NODE_ID] === "string") nodes.set(node[NODE_ID], node);
        } else if (name === "edges" && Array.isArray(value)) {
            for (const edge of value) if (edge && typeof edge[EDGE_ID] === "string") edges.set(edge[EDGE_ID], edge);
        } else {
            fields[name] = value;
        }
    }
    return { nodes, edges, fields };
}

/** The dataflow the canvas was built from (or saved as), and on which load. */
export interface LoadedDataflow {
    epoch: number;
    projectId: string | null;
    dataflow: Fields | null;
    /** The canvas as {@link DataflowDocBridge.canvasNow} took it when the
     *  dataflow was made from it: the bind writes what changed after. */
    canvas?: Fields;
}

export interface DataflowDocBridge {
    /** Whether the canvas is bound to the doc. */
    bound(): boolean;
    /** Resolves true once the canvas is bound to the doc, false when it is not
     *  within *timeoutMs*, and false at once for a canvas that binds to none
     *  (the dashboard's). */
    whenBound(timeoutMs?: number): Promise<boolean>;
    /** Write what the canvas holds now, then wait for the server to keep this
     *  tab's every change. Whether it kept them: false when the canvas is not
     *  bound, or the wait ran out. */
    whenKept(): Promise<boolean>;
    /** Whether the server refused a change of this tab's for good
     *  (`DataflowDocProvider.refused`). */
    refused(): boolean;
    /** The canvas as the doc would hold it now: what a dataflow made from the
     *  canvas starts as, so its bind writes only what changed after. */
    canvasNow(): Fields;
    /** The dataflow as it stands: the doc's, or, on a canvas bound to none,
     *  the canvas's, each node's code as its editor shows it. */
    dataflowNow(): Fields;
    /** How many changes the doc has taken since the canvas bound to it. */
    changes(): number;
    /** On a bound canvas about to lose *nodeIds*: *then* gets the doc's
     *  dataflow right before the write that takes them out and right after it,
     *  which differ in nothing anyone else changed meanwhile. It is not told
     *  of nodes that went with someone else's change, nor, asked again before
     *  that write, of the ones asked about first. */
    aroundRemoval(nodeIds: readonly string[], then: (found: Fields, left: Fields) => void): void;
    /** Take back the change that made *left* of *before*, for every tab: only
     *  what it changed, and a node's code only while it reads as *left*'s. */
    takeBack(left: Fields, before: Fields): void;
    /** This tab's drag: the others see it live. */
    noteDrag(changes: NodeChange[]): void;
    /** Who else is editing *nodeId*'s code. */
    editorsOf(nodeId: string): string[];
    /** Tell the others this tab removes *nodeIds* now. */
    noteRemoval(nodeIds: string[]): void;
    /** *nodeId*'s data changed in place, with no new node (a widget's value,
     *  a selection tag): write it now. */
    noteNodeData(nodeId: string): void;
}

export interface DataflowDocDeps {
    binding: DocBinding | null;
    /** Whether this canvas binds when its dataflow's doc is there: every
     *  canvas but the dashboard's. Its load is taken as soon as it holds it,
     *  so what it changes before the doc's first sync goes in with the bind. */
    bindable?: boolean;
    /** The canvas bound to *provider*'s doc, and unbound from it. */
    onBound?: (provider: DataflowDocProvider) => void;
    onUnbound?: () => void;
    canWrite: boolean;
    /** Whether this tab reads and adds to the dataflow's history, which the
     *  server keeps while the canvas is bound: an owner's and an invited
     *  editor's do, a watcher's never. */
    readsHistory: boolean;
    nodes: Node[];
    edges: Edge[];
    setNodes: React.Dispatch<React.SetStateAction<Node[]>>;
    setEdges: React.Dispatch<React.SetStateAction<Edge[]>>;
    reactFlow: ReactFlowInstance;
    workflowNameRef: React.MutableRefObject<string>;
    workflowGoalRef: React.MutableRefObject<string>;
    workflowDescriptionRef: React.MutableRefObject<string>;
    workflowCategoriesRef: React.MutableRefObject<HandCategories>;
    scenariosRef: React.MutableRefObject<Scenario[]>;
    scenarioSetsRef: React.MutableRefObject<ScenarioSet[]>;
    autoRunRef: React.MutableRefObject<boolean>;
    /** Each changes on what the writer reads, so a commit that changes one writes it. */
    scenarios: unknown;
    scenarioSets: unknown;
    workflowName: string;
    workflowGoal: string;
    workflowDescription: string;
    workflowCategories: unknown;
    autoRun: boolean;
    loadedDataflowRef: React.MutableRefObject<LoadedDataflow | null>;
    /** The dataflow fields the doc changed, set as a load sets them, each
     *  scenario's lists read against the nodes *nodeIds* and the connections
     *  *edges* the same change leaves. */
    takeDataflowFields: (fields: Fields, nodeIds: string[], edges?: Fields[]) => void;
    /** Each scenario's outcomes as the canvas's write keeps them (*saved*),
     *  set without marking the dataflow Unsaved: an empty list the write
     *  filled with what its scenario feeds, or a list it cut to the nodes its
     *  scenario still feeds, as every other tab takes it. */
    takeFilledOutcomes?: (saved: Scenario[]) => void;
    /** Run *apply* with nothing it does marking the dataflow Unsaved. */
    quietly: <T>(apply: () => T) => T;
    markNodeStale: (nodeId: string) => void;
    /** A node the canvas adds, with the result this canvas had for it. */
    asItWas?: (node: Node) => Node;
    /** A change brought nodes back: whether the results of *nodeIds* hold. */
    recheckResults?: (nodeIds: Iterable<string>) => void;
    addNode: (node: Node, customWorkflowName?: string, provenance?: boolean) => void;
    /** Whether it took the edge: false for one it refused. */
    onConnect: (connection: any, custom_nodes?: any, custom_edges?: any, custom_workflow?: string, provenance?: boolean, skipValidation?: boolean) => boolean | void;
    onEdgesDelete: (edges: Edge[], options?: { remote?: boolean; remaining?: Edge[] }) => void;
    onNodesDelete: (changes: NodeChange[]) => void;
    onNodesChange: (changes: NodeChange[]) => void;
    applyNewOutput: (output: IOutput) => void;
    interactionsCallback: (interactions: any, nodeId: string) => void;
    applyNewPropagation: (propagation: IPropagation) => void;
    defaultSaveOutputDataset: boolean;
    takeCanvasPosition?: (nodeId: string, position: { x: number; y: number }) => boolean;
    setDashboardPins: React.Dispatch<React.SetStateAction<any>>;
    showToast: (message: string, variant?: any, options?: any) => void;
}

export function useDataflowDoc(deps: DataflowDocDeps): DataflowDocBridge {
    const { binding, nodes, edges, setNodes, setEdges, reactFlow, loadedDataflowRef } = deps;
    const provider = binding?.synced ? binding.provider : null;

    // The latest of everything the callbacks below read, written each render.
    const latest = useRef(deps);
    latest.current = deps;

    /** The bound provider, and the load it was bound on. */
    const boundRef = useRef<{ provider: DataflowDocProvider; epoch: number; detach: () => void } | null>(null);
    /** The canvas's Trill when the writer last ran (null: not taken yet). */
    const writerBaseRef = useRef<Fields | null>(null);
    /** The canvas's Trill right after its load, and that load's epoch. */
    const loadedCanvasRef = useRef<{ epoch: number; trill: Fields } | null>(null);
    /** The doc's Trill as the canvas last took it. */
    const docStateRef = useRef<DocState | null>(null);
    /** The doc's connections the canvas does not hold, for the load's epoch:
     *  those its load or `onConnect` did not take, and those that left the
     *  canvas with their node while the doc keeps them for the server. */
    const notHeldRef = useRef<{ epoch: number; ids: Set<string> }>({ epoch: -1, ids: new Set() });
    /** Each canvas node's last Trill, and what it was taken from. */
    const cacheRef = useRef(new Map<string, CachedTrill>());
    /** What the canvas took from the doc, as it built it, that the writer's
     *  base does not hold yet (`foldTaken`). */
    const takenRef = useRef<Taken>(nothingTaken());
    /** The dataflow's history while the canvas is bound to this load's doc. */
    const historyRef = useRef<ServerHistory | null>(null);
    /** The bridge's `whenKept`, as of this render. */
    const whenKeptRef = useRef<() => Promise<boolean>>(async () => false);
    /** Who waits for the canvas to bind. */
    const boundWaitersRef = useRef(new Set<() => void>());
    /** The bridge's `changes`. */
    const changesRef = useRef(0);
    /** The bridge's `aroundRemoval`, until the write it waits for. */
    const removalRef = useRef<{ nodeIds: readonly string[]; then: (found: Fields, left: Fields) => void } | null>(null);
    /** The mark of the last rewrite of each node's code the writer took. */
    const rewritesTakenRef = useRef(new Map<string, number>());
    /** Nodes another tab drags now, and those it dropped whose place is due. */
    const remoteDragRef = useRef(new Set<string>());
    const droppedRef = useRef(new Map<string, ReturnType<typeof setTimeout>>());
    /** This tab's drag: when it was last told the others, its newest place,
     *  and the timer that tells that place once `DRAG_EVERY_MS` has passed. */
    const dragSentRef = useRef(0);
    const dragNextRef = useRef<DragState | null>(null);
    const dragTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const runtime = (): CodeNodeRuntime => ({
        pythonInterpreter,
        jsInterpreter,
        outputCallback: (nodeId: string, output: unknown, options?: OutputOptions) =>
            latest.current.applyNewOutput({ nodeId, output, ...options } as IOutput),
        interactionsCallback: latest.current.interactionsCallback,
        propagationCallback: latest.current.applyNewPropagation,
        defaultSaveOutputDataset: latest.current.defaultSaveOutputDataset,
        position: () => ({ x: 0, y: 0 }),
    });

    /** The dataflow's own fields as the canvas holds them, each scenario in
     *  its set against the nodes *nodeIds* and the connections *edges*. */
    const canvasFields = useCallback((nodeIds: string[], edges: any[]): Fields => {
        const current = latest.current;
        const dataflow: Fields = {
            name: current.workflowNameRef.current,
            task: current.workflowGoalRef.current ?? "",
        };
        if (current.workflowDescriptionRef.current) dataflow.description = current.workflowDescriptionRef.current;
        dataflow.categories = current.workflowCategoriesRef.current;
        dataflow.autoRun = current.autoRunRef.current;
        // Each scenario in its set, with its context and outcomes, as the
        // server keeps them (`projects/scenario_sets.py`).
        const filled = normalizeScenarioSets(
            normalizeScenarios(current.scenariosRef.current, nodeIds), current.scenarioSetsRef.current,
            nodeIds, edges, dataflow.name,
        );
        dataflow.scenarios = filled.scenarios;
        dataflow.scenarioSets = filled.sets;
        return dataflow;
    }, []);

    /** The canvas as a save writes it, the sections the server owns left out. */
    const canvasTrill = useCallback((): Fields => {
        const current = latest.current;
        const cache = cacheRef.current;
        const seen = new Set<string>();
        const trillNodes: Fields[] = [];
        for (const node of current.nodes) {
            seen.add(node.id);
            const cached = cache.get(node.id);
            const held = (node as any).dragging || remoteDragRef.current.has(node.id) || droppedRef.current.has(node.id);
            if (cached && (held || sameNodeData(cached, node))) {
                trillNodes.push(cached.trill);
                continue;
            }
            const trill = writerTrillOf(node);
            cache.set(node.id, { node, ...nodeDataKeys(node), trill });
            trillNodes.push(trill);
        }
        for (const id of Array.from(cache.keys())) if (!seen.has(id)) cache.delete(id);
        const edges = trillEdgesOf(current.edges);
        return { nodes: trillNodes, edges, ...canvasFields(trillNodes.map((n) => n.id as string), edges) };
    }, [canvasFields]);

    /** Write what the canvas changed since the writer last ran into the doc:
     *  what it took from the doc meanwhile, as it built it, is the base's
     *  first (`foldTaken`), so only what this tab changed is written. */
    const write = useCallback(() => {
        const bound = boundRef.current;
        if (!bound || !latest.current.canWrite) return;
        if (latest.current.loadedDataflowRef?.current?.epoch !== bound.epoch) return;
        const target = canvasTrill();
        // An outcomes list the write fills or cuts (`normalizeScenarioSets`)
        // is this canvas's too, as the doc brings it to every other tab.
        latest.current.takeFilledOutcomes?.(target.scenarios as Scenario[]);
        const last = writerBaseRef.current;
        writerBaseRef.current = target;
        if (!last) return;
        const { doc } = bound.provider;
        const base = overRewritten(
            foldTaken(last, target, takenRef.current), latest.current.nodes, doc, rewritesTakenRef.current);
        const kept = new Set((target.nodes as Fields[]).map((n) => n.id as string));
        // Only this tab's own removals are noted: a node the doc no longer
        // holds went with someone else's change, which this canvas only took.
        const inDoc = doc.getMap("nodes");
        const removed = (base.nodes as Fields[]).map((n) => n.id as string)
            .filter((id) => !kept.has(id) && inDoc.has(id));
        if (removed.length) noteRemoval(bound.provider.awareness, removed);
        const told = removalRef.current?.nodeIds.every((id) => !kept.has(id)) ? removalRef.current : null;
        if (told) removalRef.current = null;
        // None of them is this tab's to take out once someone else did.
        const found = told?.nodeIds.some((id) => removed.includes(id)) ? docToDataflow(doc) : null;
        doc.transact(() => applyDataflow(doc, withoutDangling(base, doc), target), CANVAS_ORIGIN);
        if (found) told!.then(found, docToDataflow(doc));
    }, [canvasTrill]);

    // ------------------------------------------------------------------
    // The doc to the canvas
    // ------------------------------------------------------------------

    /** Add *node* back as this tab last had it, with its connections whose
     *  other end remains. */
    const putBack = useCallback((node: Node, attached: Edge[]) => {
        const current = latest.current;
        if (current.nodes.some((n) => n.id === node.id)) return;
        const code = node.data?.code;
        const fresh = buildCodeNode(node.data?.nodeType, {
            ...nodeMetaFromTrill(trillNodeOf(node), () => node.position),
            ...(typeof code === "string" ? { code } : {}),
        }, runtime());
        current.addNode(fresh, current.workflowNameRef.current, true);
        const survivors = attached.filter((edge) => {
            const other = edge.source === node.id ? edge.target : edge.source;
            return current.nodes.some((n) => n.id === other);
        });
        if (survivors.length === 0) return;
        // Connected outside a setNodes updater: onConnect hands the source's
        // output over with a setNodes of its own, which an updater React runs
        // at once would replace with the nodes it returns. Each survivor's
        // other end is on the canvas, and the node comes back as *fresh*.
        const all = [...current.nodes, fresh];
        const connected = [...reactFlow.getEdges()];
        for (const edge of survivors) {
            // One the doc kept for the server is the canvas's again.
            if (current.onConnect({ ...edge }, all, connected, current.workflowNameRef.current, true, true) !== false) {
                notHeldRef.current.ids.delete(edge.id);
            }
            connected.push(edge);
        }
    }, [reactFlow]);

    /** Someone else removed *node* while this tab was editing its code. */
    const removedWhileEditing = useCallback((node: Node, attached: Edge[]) => {
        const awareness = boundRef.current?.provider.awareness;
        const say = (who: string | null) => {
            latest.current.showToast(
                `${who ?? "Someone"} removed this node while you were editing it.`,
                "warning",
                { action: { label: "Put it back", onClick: () => putBack(node, attached) }, stay: true },
            );
        };
        const named = removerOf(awareness, node.id);
        if (named || !awareness) {
            say(named);
            return;
        }
        // The note travels apart from the doc's change: wait a moment for it.
        let done = false;
        const onChange = () => {
            const who = removerOf(awareness, node.id);
            if (!who || done) return;
            done = true;
            awareness.off("change", onChange);
            say(who);
        };
        awareness.on("change", onChange);
        setTimeout(() => {
            if (done) return;
            done = true;
            awareness.off("change", onChange);
            say(null);
        }, REMOVER_WAIT_MS);
    }, [putBack]);

    /** Carry what the doc changed (*prev* to *next*) onto the canvas: every
     *  entry, or those *touched* names. What changes comes from the doc's
     *  change alone, never from the canvas as React last drew it, and each
     *  change is a keyed update: it finds a node or a connection an earlier
     *  change gave the canvas whether or not the canvas has drawn it yet. A
     *  node that comes back shows the result this canvas had for it
     *  (`useLeftNodes`). No version is recorded here: whoever made the change
     *  has it. */
    const applyToCanvas = useCallback((
        prev: DocState,
        next: DocState,
        touched?: { nodes: Set<string>; edges: Set<string>; fields: Set<string> },
    ) => {
        const current = latest.current;
        const held = boundRef.current?.provider;
        const doc = held?.doc;
        const awareness = held?.awareness;
        const notHeld = notHeldRef.current.ids;
        // What the canvas takes here, as it builds it, which the writer's base
        // takes once the canvas shows it (`foldTaken`).
        const fromDoc = takenRef.current;
        const nodeIds = touched?.nodes ?? new Set([...prev.nodes.keys(), ...next.nodes.keys()]);
        const edgeIds = touched?.edges ?? new Set([...prev.edges.keys(), ...next.edges.keys()]);
        const fieldNames = touched?.fields ?? new Set([...Object.keys(prev.fields), ...Object.keys(next.fields)]);

        // The dataflow's own fields.
        const fields: Fields = {};
        for (const name of fieldNames) {
            if (!same(prev.fields[name] ?? null, next.fields[name] ?? null)) fields[name] = next.fields[name];
        }
        // Read against the connections the change leaves, not those the canvas
        // still holds: an Undo that takes a connection away and empties the
        // outcomes it filled, in one change, leaves the list empty.
        if (Object.keys(fields).length > 0) {
            current.takeDataflowFields(fields, Array.from(next.nodes.keys()), Array.from(next.edges.values()));
        }

        // Connections that went or changed, before the nodes. Only one the
        // canvas holds has what it handed its target to take back.
        const goneEdges: Edge[] = [];
        const offCanvas = new Set<string>();
        const newEdges: Fields[] = [];
        for (const id of edgeIds) {
            const was = prev.edges.get(id);
            const now = next.edges.get(id);
            if (was && now && same(was, now)) continue;
            if (was) {
                offCanvas.add(id);
                if (!notHeld.has(id)) goneEdges.push(canvasEdgeFromTrill(was));
                notHeld.delete(id);
                fromDoc.edges.delete(id);
            }
            if (now) newEdges.push(now);
        }

        const removedNodes: string[] = [];
        const addedNodes: Node[] = [];
        const patches = new Map<string, { data: Fields; position?: { x: number; y: number }; restamp: boolean }>();
        for (const id of nodeIds) {
            const was = prev.nodes.get(id);
            const now = next.nodes.get(id);
            if (!now) {
                if (!was) continue;
                removedNodes.push(id);
                fromDoc.nodes.delete(id);
                // Only a drawn node has an editor: the warning, and Put it
                // back, take it and its connections as this tab shows them.
                const onCanvas = current.nodes.find((n) => n.id === id);
                const editing = (awareness?.getLocalState() as { editing?: string | null } | null)?.editing;
                if (onCanvas && editing === id) {
                    removedWhileEditing(onCanvas, current.edges.filter((e) => e.source === id || e.target === id));
                }
                continue;
            }
            if (!was || was.type !== now.type) {
                if (was) removedNodes.push(id);
                const added = buildCodeNode(now.type, nodeMetaFromTrill(now, () => ({ x: 0, y: 0 })), runtime());
                addedNodes.push(added);
                fromDoc.nodes.set(id, takenWhole(writerTrillOf(added)));
                continue;
            }
            if (same(was, now)) continue;
            const { keys, trill } = changedNodeData(was, now);
            if (keys.size === 0) continue;
            const built = buildCodeNode(now.type, nodeMetaFromTrill(now, () => ({ x: 0, y: 0 })), runtime());
            const data: Fields = {};
            let position: { x: number; y: number } | undefined;
            const editorHasIt = !!doc && isBound(doc, id);
            for (const key of keys) {
                // A place the doc no longer gives leaves the node where it is.
                if (key === "position") {
                    if (typeof now.x === "number" && typeof now.y === "number") position = built.position;
                }
                // Its editor took the code already, and the node takes it from there.
                else if ((key === "code" || key === "defaultCode") && editorHasIt) continue;
                else data[key] = (built.data as Fields)[key];
            }
            // What the canvas takes of the doc's change, as it builds it.
            const placed = position !== undefined;
            noteTakenNode(fromDoc, id, writerTrillOf(built), trill, (key) => key in data || (key === "position" && placed));
            // A place the notebook view takes for its canvas spot: the node
            // stays in its cell, and a new node object has the view stamp it.
            let restamp = false;
            if (position) {
                remoteDragRef.current.delete(id);
                const due = droppedRef.current.get(id);
                if (due) clearTimeout(due);
                droppedRef.current.delete(id);
                if (current.takeCanvasPosition?.(id, position) === true) {
                    position = undefined;
                    restamp = true;
                }
            }
            if (Object.keys(data).length > 0 || position || restamp) patches.set(id, { data, position, restamp });
            const stale = [...trill].filter((name) =>
                STALE_WHEN_CHANGED.has(name) && (name !== "widgets" || widgetsChangeOutput(now.type)));
            if (stale.length > 0 && !(stale.length === 1 && stale[0] === CONTENT && editorHasIt)) {
                current.markNodeStale(id);
            }
            if (trill.has("dashboardPinned")) {
                const pinned = !!now.dashboardPinned;
                current.setDashboardPins((pins: Fields) => ({ ...pins, [id]: pinned }));
            }
        }

        // What the doc changed on this canvas, in the page's log: what a
        // collaborator, an agent or the server did shows there by node.
        if (patches.size || addedNodes.length || removedNodes.length || newEdges.length || offCanvas.size
            || Object.keys(fields).length) {
            console.log("[curio-doc] the dataflow's doc changed this canvas: " + JSON.stringify({
                nodes: Array.from(patches.entries()).map(([id, patch]) =>
                    `${id}: ${[...Object.keys(patch.data), ...(patch.position ? ["position"] : [])].join(", ") || "its place"}`),
                added: addedNodes.map((node) => node.id),
                removed: removedNodes,
                connections: { added: newEdges.map((edge) => edge.id), removed: Array.from(offCanvas) },
                fields: Object.keys(fields),
            }));
        }

        // What the canvas loses: connections first, as the Delete key sends
        // them. A removed node's connections the doc keeps, for the server to
        // take out, leave the canvas too, which then no longer holds them. A
        // node of another type comes back below, and its connections with it.
        const gone = new Set(removedNodes);
        if (gone.size > 0) {
            for (const [id, edge] of next.edges) {
                if (offCanvas.has(id) || !(gone.has(edge.source as string) || gone.has(edge.target as string))) continue;
                offCanvas.add(id);
                if (!notHeld.has(id)) goneEdges.push(canvasEdgeFromTrill(edge));
                notHeld.add(id);
                fromDoc.edges.delete(id);
                if (prev.edges.has(id) && next.nodes.has(edge.source as string) && next.nodes.has(edge.target as string)) {
                    newEdges.push(edge);
                }
            }
        }
        // The connections the canvas holds once this change lands, its new ones aside.
        const newIds = new Set(newEdges.map((edge) => edge[EDGE_ID] as string));
        const kept: Edge[] = goneEdges.length > 0 || newEdges.length > 0
            ? Array.from(next.edges.values())
                .filter((edge) => !notHeld.has(edge[EDGE_ID] as string) && !newIds.has(edge[EDGE_ID] as string))
                .map((edge) => canvasEdgeFromTrill(edge))
            : [];
        if (goneEdges.length) current.quietly(() => current.onEdgesDelete(goneEdges, { remote: true, remaining: kept }));
        if (offCanvas.size || gone.size) {
            setEdges((eds) => eds.filter((e) => !offCanvas.has(e.id) && !gone.has(e.source) && !gone.has(e.target)));
        }
        if (removedNodes.length) {
            const changes = removedNodes.map((id) => ({ id, type: "remove" as const }));
            current.quietly(() => current.onNodesDelete(changes));
            current.onNodesChange(changes);
        }
        if (patches.size) {
            setNodes((nds) => nds.map((n) => {
                const patch = patches.get(n.id);
                if (!patch) return n;
                // A node this tab drags keeps its place.
                const position = (n as any).dragging ? undefined : patch.position;
                if (!position && !patch.restamp && Object.keys(patch.data).length === 0) return n;
                return { ...n, ...(position ? { position } : {}), data: { ...n.data, ...patch.data } };
            }));
        }
        for (const node of addedNodes) {
            current.quietly(() => current.addNode(current.asItWas?.(node) ?? node, current.workflowNameRef.current, false));
        }
        // Connected outside a setNodes updater. onConnect hands the source's
        // output over with a setNodes of its own, and React runs an updater at
        // once when the canvas has nothing left to render: the hand-over then
        // comes first, and the nodes the updater returns replace it. The nodes
        // and connections it checks the new ones against are the doc's, each
        // node built as a load builds it.
        if (newEdges.length) {
            const added = new Map(addedNodes.map((node) => [node.id, node]));
            const all = Array.from(next.nodes, ([id, now]) => added.get(id)
                ?? buildCodeNode(now.type, nodeMetaFromTrill(now, () => ({ x: 0, y: 0 })), runtime()));
            current.quietly(() => {
                const connected = [...kept];
                for (const edge of newEdges) {
                    const canvasEdge: Edge = canvasEdgeFromTrill(edge);
                    // React Flow holds one connection between two handles.
                    const twin = connected.some((e) => sameHandles(e, canvasEdge));
                    const taken = current.onConnect(canvasEdge, all, connected, current.workflowNameRef.current, false, true) !== false;
                    if (taken && !twin) {
                        connected.push(canvasEdge);
                        notHeld.delete(canvasEdge.id);
                        fromDoc.edges.set(canvasEdge.id, trillEdgesOf([canvasEdge])[0]);
                    } else {
                        notHeld.add(canvasEdge.id);
                    }
                }
            });
        }
        if (addedNodes.length > 0) {
            current.recheckResults?.([
                ...addedNodes.map((node) => node.id), ...patches.keys(),
                ...[...goneEdges, ...newEdges].map((edge) => edge.target as string),
            ]);
        }
        // The dataflow's own fields as the canvas holds them now, its
        // scenarios set against the nodes and connections it holds once this
        // change lands.
        if (Object.keys(fields).length > 0) {
            const drawn = Array.from(next.edges.values()).filter((edge) => !notHeld.has(edge[EDGE_ID] as string));
            const own = canvasFields(Array.from(next.nodes.keys()), drawn);
            for (const name of Object.keys(fields)) fromDoc.fields.set(name, valueAt(own, name));
        }
    }, [removedWhileEditing, setNodes, setEdges, canvasFields]);

    // ------------------------------------------------------------------
    // Binding
    // ------------------------------------------------------------------

    /** The doc's observers and awareness's, on *held*: what changes in the
     *  doc reaches the canvas, and so do everyone else's drags. */
    const attach = useCallback((held: DataflowDocProvider): (() => void) => {
        const doc = held.doc;
        const nodesMap = doc.getMap("nodes");
        const edgesMap = doc.getMap("edges");
        const fieldsMap = doc.getMap("dataflow");
        const scenariosMap = doc.getMap("scenarios");
        const scenarioOrder = doc.getArray("scenarioOrder");
        const scenarioSetsMap = doc.getMap("scenarioSets");
        const scenarioSetOrder = doc.getArray("scenarioSetOrder");
        const touched = { nodes: new Set<string>(), edges: new Set<string>(), fields: new Set<string>() };
        let whole = false;

        const onNodes = (events: Array<Y.YEvent<any>>) => {
            for (const event of events) {
                if (event.target === nodesMap) event.changes.keys.forEach((_change, key) => touched.nodes.add(key));
                else if (event.path.length > 0) touched.nodes.add(String(event.path[0]));
            }
        };
        const onEdges = (event: Y.YMapEvent<unknown>) => {
            event.changes.keys.forEach((_change, key) => touched.edges.add(key));
        };
        const onFields = (event: Y.YMapEvent<unknown>) => {
            event.changes.keys.forEach((_change, key) => {
                if (key === "nodes" || key === "edges") whole = true;
                touched.fields.add(key);
            });
        };
        const onScenarios = () => {
            touched.fields.add("scenarios");
        };
        const onScenarioSets = () => {
            touched.fields.add("scenarioSets");
        };

        const onTransaction = (transaction: Y.Transaction) => {
            if (!touched.nodes.size && !touched.edges.size && !touched.fields.size && !whole) return;
            changesRef.current += 1;
            const state = docStateRef.current;
            const changed = {
                nodes: new Set(touched.nodes),
                edges: new Set(touched.edges),
                fields: new Set(touched.fields),
            };
            const wasWhole = whole;
            touched.nodes.clear();
            touched.edges.clear();
            touched.fields.clear();
            whole = false;
            if (!state || boundRef.current?.provider !== held) return;
            let next: DocState;
            if (wasWhole) {
                next = docStateOf(docToDataflow(doc));
            } else {
                next = { nodes: new Map(state.nodes), edges: new Map(state.edges), fields: { ...state.fields } };
                for (const id of changed.nodes) {
                    const node = nodesMap.get(id);
                    if (node === undefined) next.nodes.delete(id);
                    else next.nodes.set(id, nodeOut(id, node) as Fields);
                }
                for (const id of changed.edges) {
                    const edge = edgesMap.get(id);
                    if (edge === undefined) next.edges.delete(id);
                    else next.edges.set(id, edgeOut(id, edge) as Fields);
                }
                for (const name of changed.fields) {
                    if (name === "scenarios" || name === "scenarioSets") {
                        const list = docToDataflow(doc)[name];
                        if (list === undefined) delete next.fields[name];
                        else next.fields[name] = list;
                    } else if (fieldsMap.has(name)) {
                        next.fields[name] = decode(fieldsMap.get(name));
                    } else {
                        delete next.fields[name];
                    }
                }
            }
            docStateRef.current = next;
            if (transaction.origin === CANVAS_ORIGIN) return;
            applyToCanvas(state, next, wasWhole ? undefined : changed);
        };

        // Everyone else's drags, live: the node follows the pointer that drags it.
        const awareness = held.awareness;
        const onPresence = () => {
            const drags = remoteDrags(awareness);
            const before = remoteDragRef.current;
            remoteDragRef.current = new Set(drags.keys());
            for (const id of before) {
                if (drags.has(id) || droppedRef.current.has(id)) continue;
                // Dropped: its place comes with the doc's change, or the node
                // goes back to the doc's place.
                droppedRef.current.set(id, setTimeout(() => {
                    droppedRef.current.delete(id);
                    const placed = docStateRef.current?.nodes.get(id);
                    if (!placed || typeof placed.x !== "number" || typeof placed.y !== "number") return;
                    setNodes((nds) => nds.map((n) => (n.id === id && (n.position.x !== placed.x || n.position.y !== placed.y)
                        ? { ...n, position: { x: placed.x, y: placed.y } }
                        : n)));
                }, DROP_WAIT_MS));
            }
            if (drags.size === 0) return;
            setNodes((nds) => nds.map((n) => {
                const place = drags.get(n.id);
                if (!place || (n as any).dragging) return n;
                if (n.position.x === place.x && n.position.y === place.y) return n;
                return { ...n, position: { x: place.x, y: place.y } };
            }));
        };

        nodesMap.observeDeep(onNodes);
        edgesMap.observe(onEdges);
        fieldsMap.observe(onFields);
        scenariosMap.observeDeep(onScenarios);
        scenarioOrder.observe(onScenarios);
        scenarioSetsMap.observeDeep(onScenarioSets);
        scenarioSetOrder.observe(onScenarioSets);
        doc.on("afterTransaction", onTransaction);
        awareness.on("change", onPresence);
        return () => {
            nodesMap.unobserveDeep(onNodes);
            edgesMap.unobserve(onEdges);
            fieldsMap.unobserve(onFields);
            scenariosMap.unobserveDeep(onScenarios);
            scenarioOrder.unobserve(onScenarios);
            scenarioSetsMap.unobserveDeep(onScenarioSets);
            scenarioSetOrder.unobserve(onScenarioSets);
            doc.off("afterTransaction", onTransaction);
            awareness.off("change", onPresence);
        };
    }, [applyToCanvas, setNodes]);

    const unbind = useCallback(() => {
        const was = boundRef.current;
        boundRef.current?.detach();
        boundRef.current = null;
        if (was) latest.current.onUnbound?.();
        if (historyRef.current && serverHistory() === historyRef.current) setServerHistory(null);
        historyRef.current = null;
        docStateRef.current = null;
        writerBaseRef.current = null;
        takenRef.current = nothingTaken();
        cacheRef.current.clear();
        remoteDragRef.current.clear();
        droppedRef.current.forEach((timer) => clearTimeout(timer));
        droppedRef.current.clear();
        if (dragTimerRef.current) clearTimeout(dragTimerRef.current);
        dragTimerRef.current = null;
    }, []);

    /** Bind the canvas to *held*'s doc, now synced, on the load *epoch*. */
    const bind = useCallback((held: DataflowDocProvider, epoch: number, loaded: Fields | null) => {
        const now = docStateOf(docToDataflow(held.doc));
        // What the canvas reflects: the doc it was bound to on this load (one
        // the server built anew since), else the dataflow it loaded, else
        // nothing, so it takes every entry of the doc. A node the canvas
        // removed since its load is not put back: its write takes it out.
        const reflected = boundRef.current?.epoch === epoch ? docStateRef.current : null;
        const previous: DocState = reflected
            ?? (loaded ? docStateOf(normalizedDataflow(loaded)) : { nodes: new Map(), edges: new Map(), fields: {} });
        // On a new load, the doc's connections the canvas does not hold are
        // those of the load that it did not draw.
        if (!reflected || notHeldRef.current.epoch !== epoch) {
            const loadedCanvas = loadedCanvasRef.current;
            const drawn = new Set(((loadedCanvas?.epoch === epoch && Array.isArray(loadedCanvas.trill.edges)
                ? loadedCanvas.trill.edges : []) as Fields[]).map((edge) => edge[EDGE_ID]));
            notHeldRef.current = { epoch, ids: new Set(Array.from(previous.edges.keys()).filter((id) => !drawn.has(id))) };
        }
        unbind();
        boundRef.current = { provider: held, epoch, detach: attach(held) };
        docStateRef.current = now;
        applyToCanvas(previous, now);
        // What the canvas changed since its load, before the doc synced, goes
        // in with the next write.
        const loadedCanvas = loadedCanvasRef.current;
        writerBaseRef.current = loadedCanvas && loadedCanvas.epoch === epoch ? loadedCanvas.trill : canvasTrill();
        // The server keeps the dataflow's history from here on: the versions
        // this canvas recorded go (ProvenanceProvider sends the runs no save
        // carried).
        TrillGenerator.forgetVersions();
        const history: ServerHistory = {
            projectId: held.projectId,
            reads: () => latest.current.readsHistory,
            whenKept: () => whenKeptRef.current(),
            codeOf: (nodeId: string) => {
                const node = held.doc.getMap("nodes").get(nodeId);
                if (node === undefined) return undefined;
                const content = (nodeOut(nodeId, node) as Fields)[CONTENT];
                return typeof content === "string" ? content : content == null ? "" : JSON.stringify(content);
            },
        };
        historyRef.current = history;
        setServerHistory(history);
        latest.current.onBound?.(held);
        const waiters = Array.from(boundWaitersRef.current);
        boundWaitersRef.current.clear();
        waiters.forEach((resolve) => resolve());
    }, [applyToCanvas, attach, canvasTrill, unbind]);

    // Each commit: take the canvas's load, bind when due, then write what the
    // canvas changed.
    useLayoutEffect(() => {
        const loaded = loadedDataflowRef?.current ?? null;
        const epoch = loaded?.epoch ?? 0;
        // Only a canvas with a doc to bind to (not the dashboard's, nor one
        // never saved) takes its load: as soon as it holds it, before the doc's
        // first sync, so what it changes meanwhile goes in with the bind. A
        // dataflow made from the canvas starts as the canvas was when it was
        // sent, so what the canvas changed after goes in too.
        if (loaded && loadedCanvasRef.current?.epoch !== epoch && (binding || (deps.bindable && loaded.projectId))) {
            if (loaded.canvas) {
                loadedCanvasRef.current = { epoch, trill: loaded.canvas };
            } else {
                // The canvas holds its load once every node the load listed is on it.
                const ids = new Set(nodes.map((n) => n.id));
                const listed = (Array.isArray(loaded.dataflow?.nodes) ? loaded.dataflow!.nodes : []) as Fields[];
                if (listed.every((n) => ids.has(n?.id))) loadedCanvasRef.current = { epoch, trill: canvasTrill() };
            }
        }
        const bound = boundRef.current;
        if (bound && (bound.epoch !== epoch || !provider || bound.provider.projectId !== loaded?.projectId)) unbind();
        if (provider && loaded && provider.projectId === loaded.projectId
            && loadedCanvasRef.current?.epoch === epoch && boundRef.current?.provider !== provider) {
            bind(provider, epoch, loaded.dataflow);
        }
        write();
    }, [nodes, edges, deps.scenarios, deps.scenarioSets, deps.workflowName, deps.workflowGoal, deps.workflowDescription,
        deps.workflowCategories, deps.autoRun, deps.canWrite, deps.bindable, binding, provider, bind, unbind, write,
        canvasTrill, loadedDataflowRef]);

    useEffect(() => () => unbind(), [unbind]);

    const bound = () => !!provider && boundRef.current?.provider === provider;

    const whenKept = async () => {
        const held = boundRef.current?.provider;
        if (!held || held !== provider) return false;
        write();
        return (await held.whenKept()) !== false;
    };
    whenKeptRef.current = whenKept;

    const whenBound = (timeoutMs: number = BIND_WAIT_MS): Promise<boolean> => {
        if (bound()) return Promise.resolve(true);
        // A canvas that binds to no doc (the dashboard's) has none to wait for.
        if (latest.current.bindable === false) return Promise.resolve(false);
        return new Promise<boolean>((resolve) => {
            const waiter = () => {
                clearTimeout(timer);
                resolve(true);
            };
            const timer = setTimeout(() => {
                boundWaitersRef.current.delete(waiter);
                resolve(false);
            }, timeoutMs);
            boundWaitersRef.current.add(waiter);
        });
    };

    return {
        bound,
        whenBound,
        whenKept,
        refused: () => boundRef.current?.provider.refused === true,
        canvasNow: () => canvasTrill(),
        dataflowNow: () => {
            const held = boundRef.current?.provider;
            if (held) return docToDataflow(held.doc);
            const trill = canvasTrill();
            const shown = new Map(latest.current.nodes.map((node) => [node.id, textOf(node)]));
            return {
                ...trill,
                nodes: (trill.nodes as Fields[]).map((node) => {
                    const code = shown.get(node[NODE_ID] as string);
                    return code ? { ...node, [CONTENT]: code } : node;
                }),
            };
        },
        changes: () => changesRef.current,
        aroundRemoval: (nodeIds, then) => {
            removalRef.current = { nodeIds, then };
        },
        takeBack: (left: Fields, before: Fields) => {
            const held = boundRef.current?.provider;
            if (!held) {
                applyToCanvas(docStateOf(left), docStateOf(before));
                takenRef.current = nothingTaken();
                return;
            }
            const was = docStateRef.current;
            if (!was || !latest.current.canWrite) return;
            // This canvas's own change, which an editor's Ctrl+Z knows, and
            // which the canvas takes from the doc as it takes another tab's.
            held.doc.transact(() => applyDataflow(held.doc, left, before), CANVAS_ORIGIN);
            applyToCanvas(was, docStateRef.current ?? was);
        },
        noteDrag: (changes: NodeChange[]) => {
            const held = boundRef.current?.provider;
            if (!held || !latest.current.canWrite) return;
            let dragging: DragState | null = null;
            let dropped = false;
            for (const change of changes) {
                if (change.type !== "position") continue;
                if (change.dragging && change.position) {
                    dragging = dragging ?? { nodes: {} };
                    dragging.nodes[change.id] = { x: change.position.x, y: change.position.y };
                } else if (change.dragging === false) {
                    dropped = true;
                }
            }
            if (dragging) {
                // At most one message every DRAG_EVERY_MS, and the newest
                // place goes when the wait ends: the place a drag stops on
                // reaches the others before its drop.
                dragNextRef.current = dragging;
                if (dragTimerRef.current) return;
                const send = () => {
                    dragTimerRef.current = null;
                    dragSentRef.current = Date.now();
                    setDrag(held.awareness, dragNextRef.current);
                };
                const wait = dragSentRef.current + DRAG_EVERY_MS - Date.now();
                if (wait <= 0) send();
                else dragTimerRef.current = setTimeout(send, wait);
            } else if (dropped) {
                if (dragTimerRef.current) clearTimeout(dragTimerRef.current);
                dragTimerRef.current = null;
                dragSentRef.current = 0;
                setDrag(held.awareness, null);
            }
        },
        editorsOf: (nodeId: string) => editorsOf(boundRef.current?.provider.awareness, nodeId),
        noteRemoval: (nodeIds: string[]) => noteRemoval(boundRef.current?.provider.awareness, nodeIds),
        noteNodeData: (nodeId: string) => {
            if (!boundRef.current) return;
            cacheRef.current.delete(nodeId);
            write();
        },
    };
}
