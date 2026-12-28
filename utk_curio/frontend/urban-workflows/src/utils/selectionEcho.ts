/**
 * Marks an output a Data Pool re-emits because of a selection, not because its
 * data changed.
 *
 * A selection comes back to every chart the pool feeds as a new `data.input`
 * carrying the same rows with fresh `interacted` flags. A chart only has to swap
 * those rows into the view it already has (useVega's hot reload) to highlight
 * them; rebuilding it would throw its own selection away. The tag is how the
 * canvas's redraw effect tells the two apart.
 *
 * The tag can also name the chart whose selection it is, when the flags are one
 * chart's: that chart already shows them. An Autark plot's highlight IS its
 * selection, so its own selection put back on it replaces the brush it is
 * drawing (an empty one erases it). A Vega chart's brush is its own state and
 * the flags recolour its rows, but a plot that filters its rows by the flags
 * would lose those the brush has yet to reach (useVega's `takeSelection`).
 *
 * Symbol keys: the object spread in `normalizeFlowInput` copies them, and
 * `JSON.stringify` never writes them, so they cannot reach a request or a saved
 * project.
 */
export const SELECTION_ECHO: unique symbol = Symbol("curio.selectionEcho");
export const SELECTION_SOURCE: unique symbol = Symbol("curio.selectionSource");

/** How an output says it is a selection coming back, and whose. */
export interface SelectionEchoOptions {
  selectionEcho?: boolean;
  /** The node whose selection the flags are, when they are one node's. */
  selectionSource?: string;
}

export function markSelectionEcho<T extends object>(output: T, source?: string): T {
  (output as any)[SELECTION_ECHO] = true;
  if (source) (output as any)[SELECTION_SOURCE] = source;
  return output;
}

export function isSelectionEcho(input: unknown): boolean {
  return !!input && typeof input === "object" && (input as any)[SELECTION_ECHO] === true;
}

const isBundle = (value: unknown): value is { data: unknown[] } =>
  !!value && typeof value === "object" && (value as any).dataType === "outputs" && Array.isArray((value as any).data);

/** The circles *input*, what reaches a node, holds in hand, from 0: one output, whatever tables it holds, is circle 0. */
export const circlesOf = (input: unknown): number[] => (isBundle(input) ? input.data.map((_table, circle) => circle) : [0]);

/**
 * Which of a node's inputs *input* brings a selection back on, by circle, none
 * when it brings anything new. One input is circle 0, or a circle for each of
 * its tables when a Data Pool hands on several. Several inputs arrive as one
 * bundle, rebuilt on every delivery, so the echoes are the circles whose value
 * changed since *previous*, and only when each such value is an echo (#662):
 * a selection that reaches two Data Pools comes back on two at once. An echo
 * left alone as another input is taken off is not one: the node has other
 * inputs than it had.
 */
export function echoedCircles(input: unknown, previous: unknown): number[] {
  if (isSelectionEcho(input)) {
    const circles = circlesOf(input);
    return previous && circlesOf(previous).length !== circles.length ? [] : circles;
  }
  if (!isBundle(input) || !isBundle(previous) || input.data.length !== previous.data.length) return [];
  const changed = input.data.flatMap((value, circle) => (value === previous.data[circle] ? [] : [circle]));
  return changed.every((circle) => isSelectionEcho(input.data[circle])) ? changed : [];
}

/** What *input* holds on *circle*, as `echoedCircles` counts circles. */
export const onCircle = (input: unknown, circle: number): unknown => (isBundle(input) ? input.data[circle] : input);

/** The node whose own selection *input* brings back, given what came before, if it is one node's. */
export function selectionEchoSource(input: unknown, previous?: unknown): string | undefined {
  const echoes = isSelectionEcho(input)
    ? [input]
    : echoedCircles(input, previous).map((circle) => onCircle(input, circle));
  const [source, ...others] = new Set(echoes.map((echo) => (echo as any)[SELECTION_SOURCE]));
  return typeof source === "string" && others.length === 0 ? source : undefined;
}
