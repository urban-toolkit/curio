/**
 * What a select of a Vega-Lite chart of several inputs picks, input by input,
 * which the line of a message to an agent says (`viewSelections.liveSelections`).
 *
 * A select reads the datasets its own plots draw (utils/vegaSelects
 * `datasetsOfSelect`), one input's (`input_1`) or every input's stacked
 * (`inputs`). In the stacked rows each says which input it is of, and is found
 * again among that input's own rows, which lack the columns stacking adds. The
 * positions a select over no fields names are the first input's (hook/useVega).
 */
import { INPUTS_DATASET } from "../vegaDatasets";
import type { VegaDataset } from "../vegaInput";
import { datasetsOfSelect } from "../vegaSelects";
import { INPUT_FIELD } from "../scenarios/stackedInputs";
import { objectRows, selectIndices, type SelectDetail } from "../selectionMatch";
import type { PickedRows } from "./viewSelections";

/**
 * What the select *name* of *spec*, as *select* holds it, picks of each input
 * of *datasets*, those the chart draws: the inputs it picks rows of, or, when
 * it picks none, the first it reads. Null for a select that reads none of them.
 */
export function picksByInput(
  spec: unknown, datasets: readonly VegaDataset[], name: string, select: SelectDetail,
): PickedRows[] | null {
  const read = datasetsOfSelect(spec, name);
  const isByPlace = Array.isArray(select.data) && select.data.some((picked) => typeof picked === "number");
  const stacked = isByPlace ? undefined : datasets.find((dataset) => dataset.name === INPUTS_DATASET && read.has(dataset.name));
  const ofStacked = stacked ? placesByInput(stacked.values, selectIndices(select, objectRows(stacked.values))) : new Map<number, number[]>();
  const picks = datasets.filter((dataset) => dataset.name !== INPUTS_DATASET).flatMap((dataset, input): PickedRows[] => {
    const isRead = isByPlace ? input === 0 : read.has(dataset.name);
    if (!isRead && !stacked) return [];
    const rows = objectRows(dataset.values);
    const own = isRead ? selectIndices(select, rows).filter((index) => index >= 0 && index < rows.count) : [];
    const picked = [...new Set([...own, ...(ofStacked.get(input) ?? [])])].sort((a, b) => a - b);
    return [{ rows, columns: rows.columns, input, picked }];
  });
  const some = picks.filter(({ picked }) => picked.length > 0);
  if (some.length > 0) return some;
  return picks.length > 0 ? [picks[0]] : null;
}

/** The rows at *indices* among the *stacked* rows of every input, by their input, each by its place among that input's rows. */
function placesByInput(stacked: readonly any[], indices: readonly number[]): Map<number, number[]> {
  const wanted = new Set(indices);
  const seen = new Map<number, number>();
  const places = new Map<number, number[]>();
  stacked.forEach((row, index) => {
    const input = row[INPUT_FIELD];
    const place = seen.get(input) ?? 0;
    seen.set(input, place + 1);
    if (!wanted.has(index)) return;
    if (!places.has(input)) places.set(input, []);
    places.get(input)!.push(place);
  });
  return places;
}
