// The views a node's selection tags can read (#662): the dataflow's Vega-Lite
// and Autark nodes, other than the node itself, each with the name it shows.
// An Autark node of several views is offered whole, its newest selection,
// then each of its views with an `id` ("Node · heights").
import { useMemo } from "react";
import { useFlowContext } from "../providers/FlowProvider";
import { isAutarkNodeType } from "../registry/declaredNodes";
import { isVegaLiteNodeType } from "../registry/vegaLiteNodes";
import { documentViews } from "../utils/autkDocumentViews";
import { getUnversionedFlowNodeType } from "../utils/flowNodeCanonicalType";
import { resolveNodeDisplayLabel } from "../utils/palettePackageFactoryDraft";

export interface SelectionView {
    /** The view's node. */
    id: string;
    label: string;
    /** The `id` of one view of an Autark node of several views; none, the whole node. */
    view?: string;
    /** That view's table, whose rows the tag's ids are read from. */
    layer?: string;
    /**
     * Set where people select a map's tiles, which are rows of no table and
     * named by their `tile_id`: `only` tiles, or, for the whole of a node of
     * several views, `too`, beside the rows of its other views.
     */
    tiles?: "only" | "too";
}

/** The document an Autark node holds now: what its editor floats, else what it loaded with. */
function documentOf(data: any): unknown {
    for (const text of [data?.code, data?.defaultCode, data?.content]) {
        if (typeof text === "string" && text.trim() !== "") return text;
    }
    return undefined;
}

/**
 * What an Autark node's document says of its selections: whether the node as a
 * whole selects tiles, and, for one of several views, its views that have an
 * `id`, each with its table, or marked as a map whose tiles people select.
 * Nothing, for a chart.
 */
function autkViewsOf(node: { type?: string | null; data?: any }): {
    whole: Pick<SelectionView, "tiles">;
    parts: Array<Pick<SelectionView, "view" | "layer" | "tiles">>;
} {
    const isAutark = isAutarkNodeType(getUnversionedFlowNodeType(node));
    const views = (isAutark ? documentViews(documentOf(node.data)) : null) ?? [];
    const ofTiles = views.filter((view) => view.tiles).length;
    const whole = ofTiles === 0 ? {} : { tiles: ofTiles === views.length ? "only" as const : "too" as const };
    if (views.length < 2) return { whole, parts: [] };
    const seen = new Set<string>();
    const parts = views.flatMap((view) => {
        if (view.id === undefined || seen.has(view.id)) return [];
        seen.add(view.id);
        return [{
            view: view.id,
            ...(view.table ? { layer: view.table } : {}),
            ...(view.tiles ? { tiles: "only" as const } : {}),
        }];
    });
    return { whole, parts };
}

/** A view: a Vega-Lite chart (registry/vegaLiteNodes) or an Autark node
 * (registry/declaredNodes), a package's too. */
function isView(kind: string): boolean {
    return isVegaLiteNodeType(kind) || isAutarkNodeType(kind);
}

function labelOf(node: { id: string; data?: any }): string {
    try {
        return resolveNodeDisplayLabel(node.data) || node.id;
    } catch {
        return node.id;
    }
}

/** The views among *nodes* other than *nodeId*, in node order, each Autark
 * node of several views followed by its views with an `id`. Two nodes with one
 * name are told apart by the start of their ids. */
export function selectionViewsOf(nodes: readonly { id: string; type?: string | null; data?: any }[], nodeId: string): SelectionView[] {
    const shown = nodes.filter((node) => node.id !== nodeId && isView(getUnversionedFlowNodeType(node)));
    const named = shown.map((node) => ({ node, label: labelOf(node) }));
    return named.flatMap(({ node, label }) => {
        const own = named.filter((other) => other.label === label).length > 1
            ? `${label} (${node.id.slice(0, 8)})`
            : label;
        const { whole, parts } = autkViewsOf(node);
        return [
            { id: node.id, label: own, ...whole },
            ...parts.map((part) => ({ id: node.id, label: `${own} · ${part.view}`, ...part })),
        ];
    });
}

export function useSelectionViews(nodeId: string): SelectionView[] {
    const flow = useFlowContext() as { nodes?: any[] };
    const computed = selectionViewsOf(flow?.nodes ?? [], nodeId);
    // The same list keeps its identity, so the panel does not redraw whenever
    // an unrelated node moves.
    const signature = JSON.stringify(computed);
    return useMemo(() => computed, [signature]);
}
