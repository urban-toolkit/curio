/**
 * Tells the inputs a load brought from those that arrive while somebody works on
 * the canvas. A load opens a dataflow with its saved results, or its dashboard,
 * or drops a scenario.
 *
 * A chart or a map whose editor is empty fills with a starter chosen from its
 * input (hook/useStarterSpec). While somebody wires the node up, that starter
 * waits for a Play. An input a load brought finds nobody wiring, so its starter
 * is drawn, as a written spec is (components/UniversalNode).
 *
 * It also tells what is only shown here: what a load brought, what came with an
 * Undo, a version put back or someone else's change, and the result of a run
 * another tab started. A node that draws its input (a chart, a map, a Data Pool,
 * a Simple View) draws that too, but nobody ran it here, so its Provenance lists
 * no run (`bringsNothingNew`).
 *
 * The values are kept beside the inputs, not marked on them as a selection's echo
 * is (./selectionEcho): a copy of one is a value of its own.
 */
import { isSelectionEcho, SELECTION_ECHO, SELECTION_SOURCE } from "./selectionEcho";

const restored = new WeakSet<object>();
const onlyShown = new WeakSet<object>();

const isObject = (value: unknown): value is object => typeof value === "object" && value !== null;

export function markRestored(input: unknown): void {
  if (!isObject(input)) return;
  restored.add(input);
  onlyShown.add(input);
}

export function markOnlyShown(input: unknown): void {
  if (isObject(input)) onlyShown.add(input);
}

/** What a node's *input* holds on each of its circles. */
function circlesOf(input: unknown): unknown[] {
  if (input == null || input === "") return [];
  const { dataType, data } = input as { dataType?: unknown; data?: unknown };
  return dataType === "outputs" && Array.isArray(data) ? data : [input];
}

/** Whether a node that drew *previous* runs nothing by drawing *input*: each
 *  value it did not hold then is only shown here, or a selection coming back.
 *  A pool hands on several tables as one value, marked whole. */
export function bringsNothingNew(input: unknown, previous: unknown): boolean {
  const old = (value: unknown) => (isObject(value) && onlyShown.has(value)) || isSelectionEcho(value);
  const before = circlesOf(previous);
  return old(input) || circlesOf(input).every((value) => before.includes(value) || old(value));
}

/** *input* for a node somebody wires up now: a copy no load brought, and no
 *  selection coming back, which the source may have handed on last. The parts
 *  of a bundle, which keep their marks, are copied too. */
export function unmarkedCopy<T>(input: T): T {
  if (!isObject(input) || Array.isArray(input)) return input;
  const { dataType, data } = input as { dataType?: unknown; data?: unknown };
  const parts = dataType === "outputs" && Array.isArray(data) ? { data: data.map(unmarkedCopy) } : {};
  const copy: any = { ...input, ...parts };
  delete copy[SELECTION_ECHO];
  delete copy[SELECTION_SOURCE];
  return copy;
}

/** Whether a load brought *input*. Several inputs arrive as one bundle, rebuilt
 *  on every delivery: a load brought it when it brought every one of them. */
export function isRestoredInput(input: unknown): boolean {
  if (!isObject(input)) return false;
  if (restored.has(input)) return true;
  const { dataType, data } = input as { dataType?: unknown; data?: unknown };
  return dataType === "outputs" && Array.isArray(data) && data.length > 0 && data.every(isRestoredInput);
}
