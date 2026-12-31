// The order Run All runs a dataflow in: the edges it follows, the levels of
// nodes it runs one after another, and the nodes a play runs.
import type { Edge, Node } from "reactflow";
import { isInteractionEdge, type EdgeLike } from "../../contracts/interactionEdges";
import { isPassThroughNode } from "../../utils/dashboardLayout";
import { NEEDS_PACKAGE, NOT_RUN } from "../../utils/nodeRunStatus";
import { resultKeysOf, runKeyOf } from "../../utils/references/runKeys";

/** The outcomes that leave a node with no result of its last run. */
const WITHOUT_RESULT: ReadonlySet<unknown> = new Set(["error", NEEDS_PACKAGE, NOT_RUN]);

/** The edges a run orders nodes by: every edge but a two-way interaction link (contracts/interactionEdges). */
export function directedEdgesOf<E extends EdgeLike>(edges: E[]): E[] {
    return edges.filter(e => !isInteractionEdge(e));
}

export function computeTopologicalLevels(nodes: Node[], edges: Edge[]): string[][] {
    const directedEdges = directedEdgesOf(edges);

    const inDegree = new Map<string, number>();
    const successors = new Map<string, string[]>();
    for (const n of nodes) { inDegree.set(n.id, 0); successors.set(n.id, []); }
    for (const e of directedEdges) {
        inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
        successors.get(e.source)!.push(e.target);
    }

    const roots = nodes.filter(n => inDegree.get(n.id) === 0);
    const isolated = roots.filter(n => (successors.get(n.id)?.length ?? 0) === 0).map(n => n.id);
    const sources  = roots.filter(n => (successors.get(n.id)?.length ?? 0) > 0).map(n => n.id);

    if (isolated.length === 0 && sources.length === 0) return [];

    const levels: string[][] = [];
    if (isolated.length > 0) levels.push(isolated);
    if (sources.length > 0) levels.push(sources);

    const remaining = new Map(inDegree);
    const visited = new Set([...isolated, ...sources]);
    let queue = sources;

    while (queue.length > 0) {
        const next: string[] = [];
        for (const id of queue) {
            for (const succ of successors.get(id) ?? []) {
                remaining.set(succ, (remaining.get(succ) ?? 0) - 1);
                if (remaining.get(succ) === 0 && !visited.has(succ)) {
                    next.push(succ);
                    visited.add(succ);
                }
            }
        }
        if (next.length > 0) levels.push(next);
        queue = next;
    }
    return levels;
}

/** What a node's last output came from. */
export interface Emitted {
    /** The input the node held when it handed its output on; not set for a restored result. */
    input?: unknown;
    /** That input brought nothing new here (utils/restoredInput). */
    onlyShown?: boolean;
    /** What made the results it read, when known. */
    madeFrom?: Map<string, string>;
}

/**
 * What made the results *nodeId* reads: each node above it with its run key
 * (*keys*), and each connection that brings a result down to it.
 */
export function madeFrom(nodeId: string, edges: Edge[], keys: Map<string, string>): Map<string, string> {
    const directedEdges = directedEdgesOf(edges);
    const made = new Map<string, string>();
    const reached = new Set([nodeId]);
    // The set grows as it is walked, up to the sources.
    for (const id of reached) {
        for (const { source, target } of directedEdges) {
            const key = keys.get(source);
            if (target !== id || key === undefined) continue;
            reached.add(source);
            made.set(source, key);
            made.set(`${source}->${id}`, "");
        }
    }
    return made;
}

/**
 * Whether each node's last result is still what made it, whatever the nodes
 * above it would give if they ran again: a test per node of *currentNodes*.
 */
function resultHolds(
    currentNodes: Node[], currentEdges: Edge[], emittedForInput: Map<string, Emitted>,
): (node: Node) => boolean {
    const resultKeys = resultKeysOf(currentNodes);
    // A chart, a pool or a map of its input hands the data on as it came, so
    // its own code changes no result below it.
    const handsOn = new Set(currentNodes.filter(isPassThroughNode).map(n => n.id));
    return (node) => {
        // A success on node.data.output, or, for the kinds that never
        // write one there, an emission for the input the node still
        // has. A node whose last run failed, or did not run for want of a
        // package, always runs again.
        const outputCode = node.data.output?.code;
        const emitted: Emitted = emittedForInput.get(node.id) ?? {};
        const emittedCurrent = "input" in emitted && emitted.input === node.data.input;
        const neverSucceeded =
            outputCode !== "success" && (WITHOUT_RESULT.has(outputCode) || !emittedCurrent);
        // #662: the key covers the node's widget values and its selection
        // tags' ids too, so a changed value or a new selection counts as
        // changed code.
        const codeChanged =
            node.data.executedCode !== undefined &&
            node.data.executedCode !== runKeyOf(node.data.code, node.data.widgets, node.data.selections);
        const made = handsOn.has(node.id) ? undefined : emitted.madeFrom;
        const madeNow = madeFrom(node.id, currentEdges, resultKeys);
        const aboveChanged = made !== undefined && (
            made.size !== madeNow.size ||
            [...madeNow].some(([what, key]) => made.get(what) !== key && !handsOn.has(what))
        );
        return !neverSucceeded && !codeChanged && !aboveChanged;
    };
}

/** The nodes whose last result is still what made it. A node edited since is
 *  out of it, and no node below one is for that alone: the marks a canvas
 *  shows (`markNodeStale`). */
export function nodesWhoseResultHolds(
    currentNodes: Node[], currentEdges: Edge[], emittedForInput: Map<string, Emitted>,
): Set<string> {
    const holds = resultHolds(currentNodes, currentEdges, emittedForInput);
    return new Set(currentNodes.filter(holds).map(n => n.id));
}

/**
 * The nodes playing *target* runs: the node, or every node of a list (a
 * scenario's levers, #662), and each ancestor whose output cannot be reused.
 * Read by the in-browser walk and by a run on the server, which reuses the
 * outputs of the other ancestors.
 */
export function nodesToRunUpTo(
    target: string | readonly string[],
    currentNodes: Node[],
    currentEdges: Edge[],
    emittedForInput: Map<string, Emitted>,
): { ancestorIds: Set<string>; willRun: Set<string> } {
    const targets = typeof target === "string" ? [target] : [...target];
    const directedEdges = directedEdgesOf(currentEdges);

    const predecessors = new Map<string, string[]>();
    for (const n of currentNodes) predecessors.set(n.id, []);
    for (const e of directedEdges) {
        predecessors.get(e.target)?.push(e.source);
    }

    const ancestorIds = new Set<string>();
    const queue = [...targets];
    while (queue.length > 0) {
        const id = queue.shift()!;
        for (const pred of predecessors.get(id) ?? []) {
            if (!ancestorIds.has(pred)) {
                ancestorIds.add(pred);
                queue.push(pred);
            }
        }
    }
    targets.forEach(id => ancestorIds.add(id));

    // Which ancestors actually need to run again.
    //
    // "It succeeded once" is not enough: a node whose code has changed since
    // that run holds an artifact its current source would not produce, and
    // reusing it made the whole downstream chain report success off stale
    // data. `executedCode` (mirrored in useNodeState) is the source that
    // produced the current output, so a mismatch means re-run.
    //
    // Nor is its own code enough: a node above it can have run alone with other
    // code since, or another node feeds it now. What made the results it read
    // is compared, never the outputs themselves, which every run names anew: a
    // node that ran again with nothing changed leaves the results below it in
    // use.
    //
    // The last clause is what makes invalidation transitive - a node feeding
    // off a re-running ancestor must re-run too, or it would pass the old
    // artifact down while its parent computed a new one.
    const holds = resultHolds(currentNodes, currentEdges, emittedForInput);
    const ancestorNodes = currentNodes.filter(n => ancestorIds.has(n.id));
    const ancestorEdges = currentEdges.filter(
        e => ancestorIds.has(e.source) && ancestorIds.has(e.target)
    );
    const willRun = new Set<string>();
    const ancestorLevels = computeTopologicalLevels(ancestorNodes, ancestorEdges);
    // computeTopologicalLevels drops anything inside a cycle. Those nodes
    // still have to be judged, or a cycle upstream of the target would
    // silently remove it from the run.
    const levelled = new Set(ancestorLevels.flat());
    const decisionOrder = [
        ...ancestorLevels,
        ancestorNodes.filter(n => !levelled.has(n.id)).map(n => n.id),
    ];
    for (const level of decisionOrder) {
        for (const nodeId of level) {
            const node = currentNodes.find(n => n.id === nodeId);
            if (!node) continue;
            const upstreamRerunning = ancestorEdges.some(
                e => e.target === nodeId && willRun.has(e.source)
            );
            if (targets.includes(nodeId) || upstreamRerunning || !holds(node)) willRun.add(nodeId);
        }
    }
    return { ancestorIds, willRun };
}

/**
 * The nodes whose output can be reused as it is, which a copy of the dataflow
 * takes along: those that a play of a node fed by every one of them would not
 * run again.
 */
export function upToDateNodes(
    currentNodes: Node[], currentEdges: Edge[], emittedForInput: Map<string, Emitted>,
): Set<string> {
    const fed: Node = { id: "\u0000fed-by-all", position: { x: 0, y: 0 }, data: {} };
    const feeding = currentNodes.map(n => ({ id: `${n.id}${fed.id}`, source: n.id, target: fed.id }));
    const { willRun } = nodesToRunUpTo(
        fed.id, [...currentNodes, fed], [...currentEdges, ...feeding], emittedForInput,
    );
    return new Set(currentNodes.map(n => n.id).filter(id => !willRun.has(id)));
}
