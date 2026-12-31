// A node's new output, passed on to the nodes it feeds, and the outputs a
// project load restores, passed on the same way.
import type React from "react";
import type { ReactFlowInstance } from "reactflow";
import { isPassThroughNode } from "../../utils/dashboardLayout";
import { resultKeysOf } from "../../utils/references/runKeys";
import { bringsNothingNew, isRestoredInput } from "../../utils/restoredInput";
import type { IOutput, NodeExecOutcome } from "./flowTypes";
import { madeFrom, type Emitted } from "./runLevels";
import type { useGraphEdits } from "./useGraphEdits";

export function useApplyOutput({
    propagateDownstreamInputs, emittedForInputRef, reactFlow, setOutputs,
    markNodeExecutedRef, scheduleInstallSyncRef, signalNodeExecDone,
}: {
    propagateDownstreamInputs: ReturnType<typeof useGraphEdits>["propagateDownstreamInputs"];
    emittedForInputRef: React.MutableRefObject<Map<string, Emitted>>;
    reactFlow: ReactFlowInstance;
    setOutputs: (fnOrValue: ((prev: IOutput[]) => IOutput[]) | IOutput[]) => void;
    markNodeExecutedRef: React.MutableRefObject<(nodeId: string) => void>;
    scheduleInstallSyncRef: React.MutableRefObject<(nodeId: string) => void>;
    signalNodeExecDone: (nodeId: string, outcome?: NodeExecOutcome) => void;
}) {
    // a box generated a new output. Propagate it to directly connected boxes
    const applyNewOutput = (newOutput: IOutput) => {
        const source = reactFlow.getNode(newOutput.nodeId);
        const input = source?.data?.input;
        const emitted = emittedForInputRef.current;
        const last = emitted.get(newOutput.nodeId);
        const handsOn = !!source && isPassThroughNode(source);
        // A Data Pool or a map that hands its input on, once or again, hands on
        // what is as new as that input was when it came.
        const onlyShown = !!newOutput.onlyShown || !!newOutput.ranNothing || (handsOn && (
            last && "input" in last && last.input === input ? !!last.onlyShown : bringsNothingNew(input, last?.input)));
        propagateDownstreamInputs(newOutput.nodeId, newOutput.output, undefined, {
            selectionEcho: newOutput.selectionEcho,
            selectionSource: newOutput.selectionSource,
            // One that hands on what a load restored to it.
            restored: handsOn && isRestoredInput(input),
            onlyShown,
        });
        emitted.set(newOutput.nodeId, {
            input,
            onlyShown,
            // An output that is no new result leaves what made the last one.
            madeFrom: newOutput.ranNothing || newOutput.selectionEcho
                ? emitted.get(newOutput.nodeId)?.madeFrom
                : madeFrom(newOutput.nodeId, reactFlow.getEdges(), resultKeysOf(reactFlow.getNodes())),
        });

        setOutputs((opts: any) => {
            let added = false;
            const newOpts = opts.map((opt: any) => {
                if (opt.nodeId == newOutput.nodeId) {
                    added = true;
                    return { ...opt, output: newOutput.output };
                }
                return opt;
            });
            if (!added) newOpts.push({ nodeId: newOutput.nodeId, output: newOutput.output });
            return newOpts;
        });

        if (!newOutput.ranNothing) markNodeExecutedRef.current(newOutput.nodeId);
        // Schedule the install BEFORE signaling done: when this is the last node of
        // the run, signalNodeExecDone → finishRunAll flushes the debounce, and we
        // need this node already queued so its dataset is included in that flush.
        // Auto-install + surface the produced dataset (debounced, gated to saver
        // producer nodes inside the handler) without a manual save.
        scheduleInstallSyncRef.current(newOutput.nodeId);
        // An output that ends no run goes on as any does, and the run waits on
        // for the node (`endsNoRun`, `ranNothing`).
        if (!newOutput.endsNoRun && !newOutput.ranNothing) signalNodeExecDone(newOutput.nodeId);
    };

    // Refill downstream `data.input` (incl. input circles `in_N`) from the outputs
    // restored by a project load. Live propagation only happens on execution and
    // on new connections, so without this every reload leaves inputs empty until
    // the user manually reruns each upstream node (dev/64). It is the one place a
    // restored output goes down, once: the load's edge replay hands none over
    // (`onConnect`'s `sourceAddedByLoad`). Deferred one tick so loadTrill's
    // nodes/edges are committed to the React Flow store first. No exec
    // bookkeeping (signalNodeExecDone / install sync): nothing executed. A load
    // names the edges it built, and what it hands down is marked as restored; a
    // step of a run another tab started names none, and is only shown here.
    const hydrateRestoredOutputs = (restored: IOutput[], edges?: readonly any[]) => {
        setTimeout(() => {
            for (const o of restored) {
                if (o?.nodeId && o.output != null && o.output !== "") {
                    propagateDownstreamInputs(o.nodeId, o.output, edges, { restored: edges !== undefined, onlyShown: true });
                }
            }
        }, 0);
    };

    return { applyNewOutput, hydrateRestoredOutputs };
}
