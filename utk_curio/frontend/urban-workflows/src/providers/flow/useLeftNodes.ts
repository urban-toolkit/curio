/**
 * What this canvas held of the nodes that left it, so that one that comes
 * back, by the Undo of a delete or a version put back, whoever did it, shows
 * the result it had, with no run. One that only draws its input draws it
 * again, a chart or a map on the starter Curio chose too (`drewBefore`, which
 * UniversalNode reads). Once the canvas has drawn the change, the
 * node's result, and those of the nodes the change joined it to, are looked at
 * again (`runLevels.nodesWhoseResultHolds`): one that is still what made it is
 * Done, any other is out of date.
 */
import React, { useCallback, useMemo, useRef } from "react";
import type { Node, ReactFlowInstance } from "reactflow";

import type { CreateCodeNodeOptions } from "../../hook/codeNodes";
import { isAutarkNodeType } from "../../registry/declaredNodes";
import { isPassThroughNode } from "../../utils/dashboardLayout";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { sandboxArtifactId } from "../../utils/flowOutputRef";
import { OUT_OF_DATE, runKeyOfData } from "../../utils/references/runKeys";
import { restoredLine, withOutputs } from "../../utils/restoredOutputs";
import { serverHistory } from "../history/serverHistory";
import { useOnceDrawn } from "./agentDockAfterRemovals";
import type { IOutput } from "./flowTypes";
import { nodesWhoseResultHolds, type Emitted } from "./runLevels";

/** What a node that left is built with again. */
type Result = Required<Pick<CreateCodeNodeOptions, "output">> & Pick<CreateCodeNodeOptions, "executedCode" | "opensWith">;

interface LeftNode {
    type: unknown;
    result: Result | null;
    output: unknown;
    /** It only draws its input, and it had. */
    drew: boolean;
}

/** The result *node* shows, whose last output is *output*, and the key of what
 *  made it. None for a node that only draws or hands on its input, which it
 *  does again once it holds it, nor for one whose run was not over. */
function resultOf(node: Node, output: unknown): Result | null {
    const shown = node.data?.output;
    if (!shown?.code || shown.code === "exec" || isPassThroughNode(node)) return null;
    const { executedCode } = node.data;
    const file = sandboxArtifactId(output);
    if (file && shown.code === "success" && isAutarkNodeType(getUnversionedFlowNodeType(node))) {
        // Drawn from its result, as when its dataflow opens, not run again.
        return { output: { code: "success", content: restoredLine(file) }, executedCode, opensWith: file };
    }
    return { output: shown, executedCode };
}

/** *result* as *data*, what the node comes back with, can show it. A node that
 *  mounts reports the result it shows as what its code made
 *  (`useNodeState`), but one marked out of date, as a load marks one: so is
 *  a result of other code, and a failure, which was reported as it came. */
function shownWith({ output, executedCode, opensWith }: Result, data: Node["data"]): Result {
    const its = output.code === "success" && executedCode === runKeyOfData(data);
    return { output: { ...output, runKey: its ? executedCode : OUT_OF_DATE }, executedCode, ...(opensWith ? { opensWith } : {}) };
}

export function useLeftNodes({ reactFlow, outputsRef, setOutputs, emittedForInputRef, markNodeExecutedRef, markNodeStaleRef }: {
    reactFlow: ReactFlowInstance;
    outputsRef: React.MutableRefObject<IOutput[]>;
    setOutputs: (fnOrValue: ((prev: IOutput[]) => IOutput[]) | IOutput[]) => void;
    emittedForInputRef: React.MutableRefObject<Map<string, Emitted>>;
    markNodeExecutedRef: React.MutableRefObject<(nodeId: string) => void>;
    markNodeStaleRef: React.MutableRefObject<(nodeId: string) => void>;
}) {
    const leftRef = useRef(new Map<string, LeftNode>());
    const dueRef = useRef(new Set<string>());
    const onceDrawn = useOnceDrawn();

    /** *nodeIds* leave the canvas now: called before their outputs go. */
    const noteLeaving = useCallback((nodeIds: readonly string[]) => {
        for (const id of nodeIds) {
            const node = reactFlow.getNode(id);
            if (!node) continue;
            const output = outputsRef.current.find((one) => one.nodeId === id)?.output;
            const drew = isPassThroughNode(node) && node.data?.output?.code === "success";
            leftRef.current.set(id, { type: node.data?.nodeType, result: resultOf(node, output), output, drew });
        }
    }, [reactFlow, outputsRef]);

    /** *node*, which the canvas adds, with the result it had here, which the
     *  nodes it feeds get as their connections come. */
    const asItWas = useCallback((node: Node): Node => {
        const left = leftRef.current.get(node.id);
        leftRef.current.delete(node.id);
        if (!left || left.type !== node.data?.nodeType) return node;
        if (left.output != null && left.output !== "") {
            setOutputs((prev) => withOutputs(prev, [{ nodeId: node.id, output: left.output } as IOutput]));
        }
        if (!left.result && !left.drew) return node;
        const shown = left.result ? shownWith(left.result, node.data) : { drewBefore: true };
        return { ...node, data: { ...node.data, ...shown } };
    }, [setOutputs]);

    /** Look at the results of *nodeIds* again once the canvas has drawn a
     *  change that brought nodes. A node that draws its input is Done once it
     *  has drawn it. */
    const recheck = useCallback((nodeIds: Iterable<string>) => {
        for (const id of nodeIds) dueRef.current.add(id);
        onceDrawn(() => {
            const due = dueRef.current;
            dueRef.current = new Set();
            // The doc has a node's code before the node's own data does.
            const nodes = reactFlow.getNodes().map((node) => {
                const code = serverHistory()?.codeOf(node.id);
                return code === undefined ? node : { ...node, data: { ...node.data, code } };
            });
            const holds = nodesWhoseResultHolds(nodes, reactFlow.getEdges(), emittedForInputRef.current);
            for (const node of nodes) {
                if (!due.has(node.id) || node.data?.output?.code !== "success" || isPassThroughNode(node)) continue;
                (holds.has(node.id) ? markNodeExecutedRef : markNodeStaleRef).current(node.id);
            }
        });
    }, [reactFlow, onceDrawn, emittedForInputRef, markNodeExecutedRef, markNodeStaleRef]);

    /** The canvas holds another dataflow. */
    const forget = useCallback(() => leftRef.current.clear(), []);

    return useMemo(() => ({ noteLeaving, asItWas, recheck, forget }), [noteLeaving, asItWas, recheck, forget]);
}
