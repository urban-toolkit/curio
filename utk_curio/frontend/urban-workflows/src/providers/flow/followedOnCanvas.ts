// The canvas as the names of its tables go (utils/references/followedNames):
// what each node makes of its input, the connections between them, and the
// tables the output of each brings.
import type { Edge, Node } from "reactflow";
import { NodeType } from "../../constants";
import {
    declaresBehavior, isAutarkNodeType, isDataPoolNodeType, isMapEditorNodeType, isSimpleViewNodeType,
} from "../../registry/declaredNodes";
import { isVegaLiteNodeType } from "../../registry/vegaLiteNodes";
import { nodeCode } from "../../utils/editFeatures/mapLayerEdits";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { circleValue, inputSlotOf, isDataEdge, isFilledSlot } from "../../utils/inputSlots";
import {
    followNames, type FollowedText, type NamingEdge, type NamingGraph, type NamingKind, type Tables,
} from "../../utils/references/followedNames";
import { tablesHeldBy } from "../../utils/tablesHeld";

const DATA_EXPORT_BEHAVIORS: ReadonlySet<string> = new Set(["data-export"]);
const DATA_EXPORT_NODE_TYPES: ReadonlySet<string> = new Set([NodeType.DATA_EXPORT]);

/** What *node* makes of its input; the server tells it alike (`_KINDS` in projects/followed_names.py). */
function kindOf(node: Node): NamingKind | null {
    const type = getUnversionedFlowNodeType(node);
    if (isDataPoolNodeType(type)) return "pool";
    if (isSimpleViewNodeType(type)) return "view";
    if (isVegaLiteNodeType(type)) return "chart";
    if (isAutarkNodeType(type)) return "autark";
    if (isMapEditorNodeType(type)) return "editor";
    return declaresBehavior(type, DATA_EXPORT_BEHAVIORS, DATA_EXPORT_NODE_TYPES) ? "export" : null;
}

/** The code or the document of *node*. Its editor's mirror of it (`data.code`) is empty, or `{}`, while the editor mounts. */
export function textOf({ data }: Node): string {
    const code = nodeCode(data);
    return code.trim() === "{}" ? String(data.defaultCode || code) : code;
}

const namingEdges = (edges: readonly Edge[]): NamingEdge[] => edges
    .filter((edge) => isDataEdge(edge) && inputSlotOf(edge.targetHandle) >= 0)
    .map(({ id, source, target, targetHandle }) => ({ id, source, target, slot: inputSlotOf(targetHandle) }));

/**
 * What follows the names of *nodes* as their connections, *edges*, change a
 * step at a time: `texts` holds what each node's texts read then. *drawn* is
 * what each new one of *edges* brings, which no circle holds yet.
 */
export function followedOnCanvas(nodes: readonly Node[], edges: readonly Edge[], drawn: ReadonlyMap<string, unknown> = new Map()) {
    const texts = new Map<string, FollowedText>();
    const byId = new Map(nodes.map((node) => [node.id, node]));
    // Each output is told by what its connection brought, on the circle it had.
    const circles = new Map(namingEdges(edges).map((edge) => [edge.id, edge]));
    const tablesOf = ({ id }: NamingEdge): Tables => {
        const edge = circles.get(id);
        const target = edge && byId.get(edge.target);
        const value = drawn.has(id) ? drawn.get(id) : target && circleValue(target.data, edge.slot);
        if (isFilledSlot(value)) return tablesHeldBy(value);
        // A document counts a connection that has brought nothing yet as one table.
        return target && ["chart", "autark"].includes(kindOf(target) ?? "") ? [null] : null;
    };
    const graph = (wires: readonly Edge[]): NamingGraph => ({
        nodes: nodes.map((node) => ({
            id: node.id, kind: kindOf(node), code: textOf(node), widgets: node.data?.widgets, ...texts.get(node.id),
        })),
        edges: namingEdges(wires),
    });
    const write = (id: string, text: FollowedText) => texts.set(id, { ...texts.get(id), ...text });
    return {
        texts,
        /**
         * One step, from the connections *before* to *after*. *own*, when given,
         * is a node whose circles moved with it, and its code once what names
         * them by circle followed, a Map Editor's layers among it.
         */
        step(before: readonly Edge[], after: readonly Edge[], own?: { id: string; code: string }) {
            const was = graph(before);
            if (own && own.code !== was.nodes.find(({ id }) => id === own.id)?.code) write(own.id, { code: own.code });
            followNames(was, graph(after), tablesOf, own?.id).forEach((text, id) => write(id, text));
        },
    };
}
