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
}

export interface IOutput extends OutputOptions {
    nodeId: string;
    output: unknown;
}

/**
 * When the selection of one view of a node last changed, as a count all
 * nodes share, the larger the newer (`at`), and, once a draw emptied a view
 * that held a selection, the count it had before (`cleared`), which the
 * selection a chart puts back after a run takes again
 * (providers/flow/interactionRoutes `stampReport`).
 */
export interface SelectStamp {
    at: number;
    cleared?: number;
}

export interface IInteraction {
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
     * On a node's own selection, as the flow keeps it: the stamp of each of
     * its views' selects, by the view (interactionRoutes `selectView`): a
     * Vega-Lite chart's selects are one view, and each Autark view's select is
     * its own. A selection a node received holds none.
     */
    stamps?: Record<string, SelectStamp>;
    /**
     * On an Autark node's own selection, as the flow keeps it: the select of
     * each view with an id that an earlier report held and this one leaves
     * out, as last told, such as the empty one a redraw sent before it forgot
     * the view (interactionRoutes `keptSelects`). Only the resolver reads it,
     * for a route out of that view's dot; `details` stays as the node sent it.
     */
    kept?: Record<string, any>;
    /**
     * On a node's own selection, as the flow keeps it: the newest stamp given
     * by the time it came, its own among them, so the count only grows,
     * though a selection put back takes an older stamp again.
     */
    newest?: number;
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
     * Why, for a node that shows no output of its own to say it: one whose
     * type no installed package provides names the type, as its card does.
     */
    message?: string;
}
