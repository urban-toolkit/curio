// The types FlowProvider shares with the rest of the app: a node's output,
// an interaction, a propagation between pools, and how a node's run ended.
import type { SelectionEchoOptions } from "../../utils/selectionEcho";

/**
 * How a node hands an output on (its `outputCallback`): `selectionEcho`, a
 * selection coming back through a Data Pool, not new data, and
 * `selectionSource` whose it is (utils/selectionEcho).
 */
export interface OutputOptions extends SelectionEchoOptions {
    /**
     * The output ends no run: it goes on to the nodes this one feeds, as any
     * output does, but a run that waits for the node does not count it as the
     * node's part ending (`signalNodeExecDone`). An Autark node's drawing that
     * a run reached the node during hands on what it drew so: the run waits
     * for the drawing it asked for (autkGrammarBehavior).
     */
    endsNoRun?: boolean;
    /**
     * The node made the output by itself, of an input that brings nothing new
     * here (utils/restoredInput): nor does the output, to the nodes it feeds.
     */
    onlyShown?: boolean;
    /**
     * The node ran nothing for the output: it is its input, going on as it
     * came with a selection back on it. It ends no run either, and a node
     * that was stale stays so.
     */
    ranNothing?: boolean;
}

export interface IOutput extends OutputOptions {
    nodeId: string;
    output: unknown;
}

export interface IInteraction {
    /** The view it was made in. One a view received can be its own, back (`ownRoutes`, ./interactionRoutes). */
    nodeId: string;
    details: any;
    priority: number; // used to solve conflicts of interactions 1 has more priority than 0
    /**
     * On a selection a node received: the view of the sending node whose
     * selection it is, when the edge leaves that view's dot (`in/out@<id>`).
     */
    fromView?: string;
    /**
     * On a selection a node received: the view of the receiving node it is
     * for, when the edge reaches that view's dot; none, the whole node.
     */
    toView?: string;
    /**
     * On a selection a node received: the sending view told it by itself, as
     * one drawn again does (`isToldByItself`, utils/references/selectionTags).
     * It gives way to the newest selection another view sent (`staysNewest`,
     * ./interactionRoutes).
     */
    byItself?: boolean;
    /**
     * On a selection an Autark node received before a Map Editor node's own
     * pick, whose place the pick takes only where it is made (`receivedByMap`,
     * ./interactionRoutes): the tables such picks were on since.
     */
    exceptOn?: Array<string | undefined>;
}

// propagating interactions between pools at different resolutions
export interface IPropagation {
    nodeId: string;
    propagation: any; // {[index]: [interaction value]}
}

// applyNewOutputs = useCallback((newOutNodeId: string, newOutput: string)

/** How a node's run ended, as the node reports it to the runner. */
export interface NodeExecOutcome {
    /** The run failed: the runner runs nothing that depends on this node. */
    failed?: boolean;
    /**
     * The node needs a package only the dataflow's owner has: it ran nothing
     * and nothing failed, but the runner runs nothing that depends on it either.
     */
    needsPackage?: boolean;
    /**
     * Why, for a node that shows no output of its own to say it: one whose
     * type no installed package provides names the type, as its card does.
     */
    message?: string;
}
