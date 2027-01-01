import type { ICodeData } from "../types/nodeTypes";

/** The four values a node's ``data-curio-node-status`` attribute can take. */
export type NodeRunStatus = "idle" | "running" | "done" | "error";

/** The ``output.code`` of a node that needs a package only the dataflow's
 *  owner has, for someone who has only the dataflow's link: it ran nothing,
 *  failed at nothing, and keeps its last result, out of date. */
export const NEEDS_PACKAGE = "needs-package";
/** The ``output.code`` of a node a run left out since a node above it needs a package. */
export const NOT_RUN = "not-run";

/**
 * Map a node's latest output onto a run status.
 *
 * The node header says the same state in a word (`nodeStatusWord`), but that is
 * a styled ``span`` matched by text, which makes every assertion about a run
 * depend on copy. This exposes the state as a stable attribute instead.
 *
 * "idle" covers a node that has never run (``output`` undefined), one that did
 * not run for want of a package (``NEEDS_PACKAGE``, ``NOT_RUN``) and one
 * whose output carries a code we do not model, so the attribute is always
 * present and callers never have to handle a missing value.
 */
export function nodeRunStatus(output?: ICodeData): NodeRunStatus {
    switch (output?.code) {
        case "success":
            return "done";
        case "exec":
            return "running";
        case "error":
            return "error";
        default:
            return "idle";
    }
}

/** The color a header's status word takes (Node.css). */
export type NodeStatusTone = "done" | "quiet" | "warning" | "error";

/** What a node's header says of its last run, or null of a node that never
 *  ran. *stale*: something that made its result has changed since. */
export function nodeStatusWord(
    output: ICodeData | undefined,
    stale: boolean,
): { text: string; tone: NodeStatusTone } | null {
    switch (output?.code) {
        case "success":
            return stale ? { text: "Stale", tone: "warning" } : { text: "Done", tone: "done" };
        case "exec":
            return { text: "Running", tone: "quiet" };
        case "error":
            return { text: "Error", tone: "error" };
        case NEEDS_PACKAGE:
            return { text: "Needs a package", tone: "warning" };
        case NOT_RUN:
            return { text: "Not run", tone: "quiet" };
        default:
            return null;
    }
}

/** What the mark on a node's icon says of its last run (NodeIconTile). */
export type NodeMark = "done" | "running" | "stale" | "error" | "package";

/** The mark of a node, which says what its word does (`nodeStatusWord`):
 *  *executed*, its result holds; *stale*, something that made its result has
 *  changed since. None for a node that never ran, though it is stale on a canvas
 *  that has yet to run it, nor for one a run left out. */
export function nodeMark(output: ICodeData | undefined, executed: boolean, stale: boolean): NodeMark | null {
    switch (output?.code) {
        case "exec":
            return "running";
        case "error":
            return "error";
        case NEEDS_PACKAGE:
            return "package";
        case "success":
            return stale ? "stale" : "done";
        default:
            return executed ? "done" : null;
    }
}

/**
 * The failure text to expose as ``data-curio-node-error``, or undefined.
 *
 * AUTK_GRAMMAR nodes render no output box — `CodeEditor`'s
 * ``[data-curio-node-output]`` is the only one, and the grammar editor has
 * none — so a failed Autark node carried its reason nowhere a test or a
 * support request could read it. The message went to a transient toast and the
 * browser console, which is why an interaction-autk-map failure in CI took a
 * month and an Allure attachment to explain (#318).
 *
 * Trimmed to keep the DOM attribute bounded; the console keeps the full text.
 */
export function nodeRunError(output?: ICodeData): string | undefined {
    if (output?.code !== "error") return undefined;
    const content = typeof output.content === "string" ? output.content : String(output.content ?? "");
    const text = content.trim();
    if (text === "") return undefined;
    return text.length > 2000 ? `${text.slice(0, 2000)}…` : text;
}
