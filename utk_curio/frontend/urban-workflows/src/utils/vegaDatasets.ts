/**
 * How a Vega-Lite spec reads a node's inputs (#662): each input is the dataset
 * `input_0`, `input_1`, ... in circle order. One input read by the whole spec
 * stays the spec's own top-level `data`, as it always has; several inputs, or a
 * part of the spec that names one, read them as named datasets.
 *
 * A spec that names the dataset `inputs` anywhere also reads every input's
 * rows stacked in circle order, each named by its scenario's box
 * (utils/scenarios/stackedInputs); a spec that does not name it stacks nothing.
 *
 * Pure, so the canvas (utils/vegaInput) and the notebook export share it.
 */

/** The dataset of every input's rows, stacked. */
export const INPUTS_DATASET = "inputs";

const isObject = (value: unknown): value is Record<string, any> =>
  value != null && typeof value === "object" && !Array.isArray(value);

/** Whether *data* reads a named dataset (and brings no rows of its own). */
export const namesDataset = (data: unknown): boolean =>
  isObject(data) && typeof data.name === "string" && data.url === undefined && data.values === undefined;

/**
 * A spec's views, each as the way down to it, itself last: the spec itself,
 * then every view below it, in a layer, a concatenation, or a facet's or a
 * repeat's inner spec.
 */
export function viewPaths(spec: any): Record<string, any>[][] {
  const paths: Record<string, any>[][] = [];
  const visit = (node: any, above: Record<string, any>[]) => {
    if (Array.isArray(node)) return node.forEach((inner) => visit(inner, above));
    if (!isObject(node)) return;
    const path = [...above, node];
    paths.push(path);
    for (const key of ["layer", "concat", "hconcat", "vconcat", "spec"]) visit(node[key], path);
  };
  visit(spec, []);
  return paths;
}

/** A spec's views, in the order `viewPaths` gives them. */
export const viewsOf = (spec: any): Record<string, any>[] => viewPaths(spec).map((path) => path[path.length - 1]);

/**
 * Whether anything below the spec's top level reads a dataset by name: a
 * layer's or a concatenated view's `data`, a facet's inner spec, or a lookup's
 * `from.data`.
 */
function readsNamedDataBelowTop(spec: any): boolean {
  return viewsOf(spec).some(
    (view) =>
      (view !== spec && namesDataset(view.data)) ||
      (Array.isArray(view.transform) ? view.transform : []).some(
        (step: any) => isObject(step?.from) && namesDataset(step.from.data),
      ),
  );
}

/**
 * Whether any part of the spec names the dataset `inputs`: its top-level
 * `data`, a layer's or a concatenated view's, a facet's inner spec, or a
 * lookup's `from.data`.
 */
export function readsInputs(spec: any): boolean {
  const isInputs = (data: unknown) => namesDataset(data) && (data as { name: string }).name === INPUTS_DATASET;
  return viewsOf(spec).some(
    (view) =>
      isInputs(view.data) ||
      (Array.isArray(view.transform) ? view.transform : []).some(
        (step: any) => isObject(step?.from) && isInputs(step.from.data),
      ),
  );
}

/**
 * The datasets the views of *spec* draw, by name: the one each view that holds
 * no other names, or the nearest above it does, *first* where none does, and
 * those its lookups read. One that brings rows of its own names none.
 */
export function datasetsDrawn(spec: any, first: string): Set<string> {
  const drawn = new Set<string>();
  const paths = viewPaths(spec);
  const isAbove = (view: unknown) => paths.some((path) => path.length > 1 && path.slice(0, -1).includes(view as any));
  for (const path of paths) {
    const view = path[path.length - 1];
    for (const step of Array.isArray(view.transform) ? view.transform : []) {
      if (isObject(step?.from) && namesDataset(step.from.data)) drawn.add((step.from.data as { name: string }).name);
    }
    if (isAbove(view)) continue;
    const data = [...path].reverse().map(({ data: own }) => own).find((own) => isObject(own));
    if (data === undefined) drawn.add(first);
    else if (namesDataset(data)) drawn.add((data as { name: string }).name);
  }
  return drawn;
}

/** Whether a spec reads a node's *inputCount* inputs as named datasets. */
export function usesNamedDatasets(spec: any, inputCount: number): boolean {
  return inputCount > 1 || readsNamedDataBelowTop(spec) || readsInputs(spec);
}
