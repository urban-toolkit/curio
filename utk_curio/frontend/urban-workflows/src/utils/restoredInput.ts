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
 * The values are kept beside the inputs, not marked on them as a selection's echo
 * is (./selectionEcho): a copy of one is a value of its own.
 */
const restored = new WeakSet<object>();

const isObject = (value: unknown): value is object => typeof value === "object" && value !== null;

export function markRestored(input: unknown): void {
  if (isObject(input)) restored.add(input);
}

/** *input* for a node somebody wires up now: a copy no load brought. The parts
 *  of a bundle, which keep their marks, are copied too. */
export function unmarkedCopy<T>(input: T): T {
  if (!isObject(input) || Array.isArray(input)) return input;
  const { dataType, data } = input as { dataType?: unknown; data?: unknown };
  const parts = dataType === "outputs" && Array.isArray(data) ? { data: data.map(unmarkedCopy) } : {};
  return { ...input, ...parts };
}

/** Whether a load brought *input*. Several inputs arrive as one bundle, rebuilt
 *  on every delivery: a load brought it when it brought every one of them. */
export function isRestoredInput(input: unknown): boolean {
  if (!isObject(input)) return false;
  if (restored.has(input)) return true;
  const { dataType, data } = input as { dataType?: unknown; data?: unknown };
  return dataType === "outputs" && Array.isArray(data) && data.length > 0 && data.every(isRestoredInput);
}
