/**
 * What this canvas held of the nodes that left it, so that one that comes
 * back, by the Undo of a delete or a version put back, whoever did it, shows
 * the result it had, with no run. Its results are what made them, so each is
 * looked at again once the canvas has drawn the change: one that still holds
 * is Done, one that something changed since is out of date, the node's own and
 * those of the nodes it feeds (`runLevels.upToDateNodes`).
 */
import React, { useCallback, useMemo, useRef } from "react";
import type { Node, ReactFlowInstance } from "reactflow";

import type { CreateCodeNodeOptions } from "../../hook/codeNodes";
import { isAutarkNodeType } from "../../registry/declaredNodes";
import { isPassThroughNode } from "../../utils/dashboardLayout";
import { getUnversionedFlowNodeType } from "../../utils/flowNodeCanonicalType";
import { sandboxArtifactId } from "../../utils/flowOutputRef";
import { restoredLine, withOutputs } from "../../utils/restoredOutputs";
import { serverHistory } from "../history/serverHistory";
import { useOnceDrawn } from "./agentDockAfterRemovals";
import type { IOutput } from "./flowTypes";
import { upToDateNodes, type Emitted } from "./runLevels";

/** What a node that left is built with again. */
type Result = Pick<CreateCodeNodeOptions, "output" | "executedCode" | "opensWith">;

interface LeftNode {
    type: unknown;
    result: Result | null;
    output: unknown;
}

/** The result *node* shows, whose last output is *output*. None for a node
 *  that only draws or hands on its input, which it does again once it holds
 *  it, nor for one whose run was not over. */
function resultOf(node: Node, output: unknown): Result | null {
    const shown = node.data?.output;
    if (!shown?.code || shown.code === "exec" || isPassThroughNode(node)) return null;
    const file = sandboxArtifactId(output);
    if (file && shown.code === "success" && isAutarkNodeType(getUnversionedFlowNodeType(node))) {
        // Drawn from its result, as when its dataflow opens, not run again.
        return {
            output: { code: "success", content: restoredLine(file) },
            executedCode: node.data.executedCode,
            opensWith: file,
        };
    }
    return { output: shown, executedCode: node.data.executedCode };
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
            leftRef.current.set(id, { type: node.data?.nodeType, result: resultOf(node, output), output });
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
        return left.result ? { ...node, data: { ...node.data, ...left.result } } : node;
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
            const holds = upToDateNodes(nodes, reactFlow.getEdges(), emittedForInputRef.current);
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
