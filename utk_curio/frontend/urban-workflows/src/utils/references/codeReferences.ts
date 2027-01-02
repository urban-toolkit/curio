/**
 * A node's references in its code (#662): chips dragged in from the strip
 * above its editor and stored as plain `[!! ... !!]` text.
 *
 * - `[!! season !!]` names one of the node's widgets;
 * - `[!! input_1 !!]` names one of its inputs, by circle, counted from 0;
 * - `[!! input_1.height !!]` names a column of that input;
 * - `[!! input_1:roads !!]` names a layer an input carries (an Autark node's
 *   tables), and `[!! input_1:roads.height !!]` a column of that layer;
 * - `[!! input_1:*roads !!]` asks for a layer by its kind, in an Autark
 *   document: the one named `roads`, or whose name ends in `_roads`;
 * - `[!! selection picked !!]` names one of the node's selection tags: the ids
 *   of the rows a view's selection picks (`selectionTags.ts`);
 * - in a Vega-Lite or Autark spec, the scenario chips write the scenarios of the
 *   node's inputs, from the label each input's rows carry (`InputScope.scenario`:
 *   the box its feeding node is in, else that node's name):
 *   `[!! scenario colors !!]` the scale `{"domain": [names], "range": [colors]}`,
 *   each box once in the order the dataflow lists the boxes, in its color, then
 *   each input from no box, in a grey of its own; `[!! scenario text_colors !!]`
 *   the same scale in the shades a text mark reads in (`tableTextColor`);
 *   `[!! scenario order !!]` the names alone; and `[!! scenario input_1 !!]` the
 *   color of input_1 in that scale. With no input from a box, the two scales
 *   are the names alone, `{"domain": [names]}`, which the grammar's own palette
 *   colors;
 * - `[!! inputs !!]` names the dataset `inputs`, which stacks a Vega-Lite
 *   chart's inputs (`utils/scenarios/stackedInputs`): a spec writes its name,
 *   `"data": {"name": "[!! inputs !!]"}` reading `"data": {"name": "inputs"}`.
 *   It is refused in code, and on a node with no input, which has nothing to
 *   stack. An Autark spec, which stacks nothing, writes the name too;
 * - `[!! inputs.sunlight !!]` names a field of that dataset.
 *
 * A widget's name has no space and no dot, and an input's chip starts
 * `input_`, so neither `scenario colors` nor `inputs.sunlight` can name a
 * widget, an input or a column: `scenario_colors` would be a widget's name,
 * and `input_1.scenario_color` a column of input_1. No widget takes the name
 * `inputs` (`INPUT_NAME_ONLY_PATTERN` in `widgetModel.ts`), and beside one
 * saved under it `[!! inputs !!]` names the dataset.
 *
 * The browser (NodeEditor, before a run) and the headless runner
 * (`utk_curio/backend/app/execution/code_references.py`) must write the same
 * code, so both are pinned to one table of cases, `codeReferences.cases.json`,
 * read by Jest and by pytest.
 *
 * A widget or selection reference standing on its own becomes a literal of
 * the editor's language: quoted text, a number, a list, a boolean (a
 * selection's ids are a list). Inside a string literal
 * it becomes the value's text, escaped for that string, so
 * `"Season: [!! season !!]"` reads `"Season: winter"`. Inside a comment it is
 * the plain text. A column reference is written the same way as a text value:
 * its name. In a Vega-Lite chart's spec, a reference where Vega-Lite reads a
 * field name (`vegaFieldPlaces`) writes each name it holds escaped for
 * Vega-Lite (`vegaFieldName`), since Vega-Lite reads a `.` or a `[` in a field
 * as a path into the row: `"field": [!! input_0.rain.mm !!]` reads
 * `"field": "rain\\.mm"`. Anywhere else in it, a title, a sort or an
 * expression, the name is written as it is. In Python and JavaScript an input reference becomes the name the
 * code reads that circle's input by, `input_<circle>` (the sandbox binds one
 * variable per wired circle, `util/input_names.py`), and a layer reference the
 * call that picks the layer out of it, `curio_layer(input_1, "roads", 1)` (the
 * sandbox's `util/input_layers.py`, and `js_wrapper.mjs`). In a Vega-Lite or
 * Autark spec an input reference is the name that input is read by,
 * `input_<i>`, and a layer reference the layer's name, written like a text
 * value too. An input of one frame with no layer name is that layer, whatever
 * the reference names, in a spec as in code: there its layer reference is
 * `input_<i>` too. One frame whose value names its layer is found by that name.
 * A layer named by the number of another circle goes by both there, `input_1_input_0`,
 * since `input_0` is what circle 0 brings (`nameOnCircle` in contracts/autkGrammar).
 * An Autark document asks for a layer by its kind, or any layer of an input
 * whose circle may stay empty, in a text that the run finds the layer by
 * (`askedText`, `withLayersFound` in contracts/autkGrammar): the page can write
 * a document before it has read its inputs, and the server never reads them
 * then, and both write the same.
 *
 * A chip spelled the old way, `[!! input 1 !!]`, is refused with a message
 * naming its new spelling.
 */

import {
  MAX_MENU_CHOICES,
  WIDGET_NAME_RE,
  choicesFrom,
  effectiveValue,
  emptyDatasetMessage,
  gonePick,
  isGoneInput,
  isMenu,
  isPicked,
  menuDefinitionProblem,
  pickProblem,
  pickedBy,
  pickedChoices,
  type Menu,
  type PickedChoices,
  type WidgetDef,
  type WidgetValue,
} from "../widgets/widgetModel";
import { askedText, asksByKind, inputTableName, layerAskedFor, nameOnCircle } from "../../contracts/autkGrammar";
import { vegaFieldName } from "../vegaFieldNames";
import { isOverCap, overCapText, selectionSize, type SelectionTag } from "./selectionTags";
import {
  SCENARIO_FIELD,
  SCENARIO_NAME_FIELD,
  anyFromABox,
  scaleLabels,
  scenarioScale,
  tableTextColor,
  type ScenarioLabel,
} from "../scenarios/scenarioColors";
import { INPUT_FIELD } from "../scenarios/stackedInputs";
import { INPUTS_DATASET } from "../vegaDatasets";

/** What a node holds: code, the document of a grammar that the page draws
 * (`json`), or a `document` that a function of its package takes as the node
 * runs (documentCall): JSON as it is written, whose chips a run writes as in
 * Python code. */
export type CodeLanguage = "python" | "javascript" | "json" | "document";

/** Whether text in *language* is JSON as it is written. */
export const isJson = (language: CodeLanguage) => language === "json" || language === "document";
/** Whether a run writes the chips of text in *language* as in Python code. */
export const runsAsPython = (language: CodeLanguage) => language === "python" || language === "document";

/** A reference as written: `[!! ... !!]`. Kept in sync with `REFERENCE_RE`
 * in `code_references.py`. */
export const REFERENCE_PATTERN = String.raw`\[!!\s*(.*?)\s*!!\]`;

/** What stands inside an input, layer or column reference: `input_1`,
 * `input_1.height`, `input_1:roads`, `input_1:roads.height`, or `input_?`
 * once its edge was deleted. A layer name holds no dot; a column name is all
 * the text after the first one. Kept in sync with `INPUT_REFERENCE_RE` in
 * `code_references.py`. */
export const INPUT_REFERENCE_PATTERN = String.raw`^input_(\d+|\?)(?::([^.]+))?(?:\.(.+))?$`;
const INPUT_REFERENCE_RE = new RegExp(INPUT_REFERENCE_PATTERN);

/** What stood inside an input reference before, `input 1` with a space,
 * refused naming its new spelling. Kept in sync with
 * `LEGACY_INPUT_REFERENCE_RE` in `code_references.py` and the sandbox's
 * `util/input_names.py`. */
export const LEGACY_INPUT_REFERENCE_PATTERN = String.raw`^input\s+(\d+|\?)((?:[:.].*)?)$`;
const LEGACY_INPUT_REFERENCE_RE = new RegExp(LEGACY_INPUT_REFERENCE_PATTERN);

/** An input named in code by typing its name, `input_1`: a name of its own,
 * not a member (`x.input_1`) and not part of a longer one. */
export const INPUT_NAME_PATTERN = String.raw`(?<![\w.$])input_(\d+)(?![\w$])`;

/** The name an input is read by, `input_1`, or `input_?` for one whose edge
 * was deleted. */
export function inputName(slot: number | null): string {
  return `input_${slot === null ? "?" : slot}`;
}

/** What stands inside a selection reference: `selection picked`. Kept in sync
 * with `SELECTION_REFERENCE_RE` in `code_references.py`. */
export const SELECTION_REFERENCE_PATTERN = String.raw`^selection\s+(.+)$`;
const SELECTION_REFERENCE_RE = new RegExp(SELECTION_REFERENCE_PATTERN);

/** What stands inside a scenario chip: `scenario colors`, `scenario
 * text_colors`, `scenario order`, or `scenario input_1` (`scenario input_?`
 * once its edge was deleted). Kept in sync with `SCENARIO_REFERENCE_RE` in
 * `code_references.py`. */
export const SCENARIO_REFERENCE_PATTERN = String.raw`^scenario\s+(.+)$`;
const SCENARIO_REFERENCE_RE = new RegExp(SCENARIO_REFERENCE_PATTERN);

/** The scenario chips that list every input's scenario: the scale of their
 * colors, the same scale in text shades, and their names in order. */
export const SCENARIO_LISTS = ["colors", "text_colors", "order"] as const;
export type ScenarioList = (typeof SCENARIO_LISTS)[number];

/** What follows `scenario` in an input's scenario chip. */
const SCENARIO_INPUT_RE = /^input_(\d+|\?)$/;

/** What stands inside a chip of a field of the dataset `inputs`:
 * `inputs.sunlight`. Kept in sync with `STACKED_REFERENCE_RE` in
 * `code_references.py`. */
export const STACKED_REFERENCE_PATTERN = String.raw`^inputs\.(.+)$`;
const STACKED_REFERENCE_RE = new RegExp(STACKED_REFERENCE_PATTERN);

/** The fields the stacking adds to every row of `inputs`, before the inputs'
 * own columns: the label's name and id, and the circle. Kept in sync with
 * `STACKED_FIELDS` in `code_references.py`. */
export const STACKED_FIELDS = [SCENARIO_NAME_FIELD, SCENARIO_FIELD, INPUT_FIELD] as const;

/** What a layer reference in Python or JavaScript calls. Kept in sync with
 * `LAYER_HELPER` in `code_references.py` and the sandbox's
 * `util/input_layers.py`. */
export const LAYER_HELPER = "curio_layer";

/** The data types of an input that is one frame: a table or a raster, as
 * `curio_layer` counts one. Kept in sync with `ONE_FRAME_TYPES` in
 * `code_references.py`. */
const ONE_FRAME_TYPES = new Set(["dataframe", "geodataframe", "raster"]);

/** The grammar of a Vega-Lite chart's spec, as a template names it
 * (`grammarId`): a JSON document of it writes a name where Vega-Lite reads a
 * field escaped. Kept in sync with `VEGA_LITE` in `code_references.py`. */
export const VEGA_LITE = "vega-lite";

export interface CodeReference {
  /** Offsets of the whole `[!! ... !!]` in the code. */
  start: number;
  end: number;
  /** What stands between the brackets, trimmed. */
  inner: string;
}

export interface ReferenceProblem {
  reference: string;
  message: string;
}

/** A table's index levels, as its envelope names them (`parseOutput`'s
 * `indexColumns` and `resettableIndexColumns`): an input's, or a layer's. */
export interface IndexLevels {
  /** Its index levels, in the index's order, when it has any
   * (`groupby(['borough', 'mode'])`'s two): the page shows them as its first
   * columns, but a Python node holds them as its index, not as columns, so
   * their chips carry a key mark and say how to read them. A level whose
   * name no chip can carry is among them, in its place. */
  indexColumns?: string[];
  /** Those of them that the next node's `reset_index()` makes a column of
   * under that name, when any: their words say to read them after it. */
  resettableIndexColumns?: string[];
}

/** How a Python node reads the index level *column* of the table *table*
 * writes in code (`input_0`, or a layer's `curio_layer` call), or null when
 * *levels* names no such level: after `reset_index()`, when that makes a
 * column of its name, else by its place in the index. */
export function indexLevelRead(
  levels: IndexLevels | undefined,
  column: string,
  table: string,
): { reset: boolean; code: string } | null {
  const position = levels?.indexColumns?.indexOf(column) ?? -1;
  if (position < 0) return null;
  return levels?.resettableIndexColumns?.includes(column)
    ? { reset: true, code: `${table}.reset_index()` }
    : { reset: false, code: `${table}.index.get_level_values(${position})` };
}

/** The index levels of *input*, or of its layer *layer*. */
export function indexLevelsOf(input: InputScope | undefined, layer?: string): IndexLevels | undefined {
  return layer === undefined ? input : (input?.layers?.find((one) => one.name === layer) ?? undefined);
}

/** What a layer reference `input_<slot>:<layer>` writes in Python or
 * JavaScript: its `curio_layer` call. */
export function layerCall(slot: number | null, layer: string, language: CodeLanguage = "python"): string {
  return `${LAYER_HELPER}(${inputName(slot)}, ${widgetLiteral(layer, language)}, ${slot})`;
}

/** One of the node's wired inputs. */
export interface InputScope extends IndexLevels {
  /** Its circle, counted from 0. */
  slot: number;
  /** The id of the edge that feeds it, which keeps its list in the node's
   * header open with it when the circles renumber. */
  edge?: string;
  /** The node that feeds it, shown on its tag and in its chips' hover. */
  label?: string;
  /** Its data type, once it has arrived. */
  dataType?: string;
  /** Its column names, once known. Absent or null before: a column chip is
   * then not checked against them. */
  columns?: string[] | null;
  /** Each column's dtype, when the input names them. */
  dtypes?: Record<string, string>;
  /** The layers it carries, once known, when it carries several (an Autark
   * node's tables). */
  layers?: LayerScope[] | null;
  /** Whether a map reads one table of it by the input's own name,
   * `input_<k>`, though it carries several layers: the only one that is no
   * layer drawn in a Map Editor, or one with no name of its own. */
  namesOne?: boolean;
  /** How many values it holds, once known, when it is a tuple: a bundle of
   * several values with no names, as a Python node's `return a, b` gives. */
  tuple?: number;
  /** The layer name of the one frame it carries, when its value names the
   * table it is read as (`layerName`, on a reference or an envelope): known
   * before the input is read. */
  layerName?: string;
  /** The label its rows carry, which the scenario chips write: the id, name,
   * color and rank of the box its feeding node is in, else that node's name in
   * `NO_SCENARIO_COLOR` (utils/scenarios/inputScenarios). Absent when it is
   * not known here, and a scenario chip that needs it says so. */
  scenario?: ScenarioLabel;
  /** The value it holds, once read for a dataset widget it picks or a menu it
   * lists (`options.pickedBy`, `options.choicesFrom`,
   * `inputScope.readInputValue`): absent until then. */
  value?: unknown;
  /** That value is on its way, or a read gave none of it. */
  reading?: true;
  unreadable?: true;
  /** It holds the several inputs of a Data Pool, none of which a menu takes
   * (`flowOutputRef.gathersInputs`). */
  several?: true;
  /** A menu's list is on it, and the node that made it, or one above that
   * node, changed since (`inputScope.changedSince`). */
  outOfDate?: true;
}

/** One layer an input carries: a Python node's dict of tables names each
 * table's index levels. */
export interface LayerScope extends IndexLevels {
  name: string;
  columns?: string[] | null;
  dtypes?: Record<string, string>;
  /** A raster, which has no columns. */
  raster?: boolean;
}

/** What a node's references can name: its widgets, its wired inputs and its
 * selection tags. */
export interface ReferenceScope {
  widgets: WidgetDef[];
  /** In circle order. */
  inputs: InputScope[];
  /** The node's selection tags, with the ids each holds. None when absent. */
  selections?: SelectionTag[];
  /** False for a node with no Widgets tab, such as a JavaScript Computation
   * node: a widget or a selection tag it lacks is then said to have no tab
   * to add it in. Absent, the node has one. */
  widgetsTab?: boolean;
  /** The circles of an Autark node that may stay empty (utils/inputSlots
   * `circlesThatMayStayEmpty`): what its document asks of one with nothing on
   * it is no mistake. */
  mayStayEmpty?: readonly number[];
}

export type ParsedReference =
  | { kind: "widget"; name: string }
  /** `slot` is null for `input_?`, the input whose edge was deleted. */
  | { kind: "input"; slot: number | null; layer?: string; column?: string }
  | { kind: "selection"; name: string }
  /** `chip` is null for a word no scenario chip is. */
  | { kind: "scenario"; chip: ScenarioList | null }
  /** `slot` is null for `scenario input_?`, the input whose edge was deleted. */
  | { kind: "scenario"; chip: "input"; slot: number | null }
  /** The dataset `inputs` itself, `[!! inputs !!]`. */
  | { kind: "dataset" }
  | { kind: "stacked"; column: string };

export type ReferenceContext = { kind: "code" } | { kind: "comment" } | { kind: "string"; quote: string };

/** What follows `scenario ` in a scenario chip, as the chip it names. */
function parseScenarioChip(rest: string): ParsedReference {
  if ((SCENARIO_LISTS as readonly string[]).includes(rest)) return { kind: "scenario", chip: rest as ScenarioList };
  const input = SCENARIO_INPUT_RE.exec(rest);
  if (input) return { kind: "scenario", chip: "input", slot: input[1] === "?" ? null : Number(input[1]) };
  return { kind: "scenario", chip: null };
}

export function parseReference(inner: string): ParsedReference {
  const m = INPUT_REFERENCE_RE.exec(inner);
  if (!m) {
    const selection = SELECTION_REFERENCE_RE.exec(inner);
    if (selection) return { kind: "selection", name: selection[1] };
    const scenario = SCENARIO_REFERENCE_RE.exec(inner);
    if (scenario) return parseScenarioChip(scenario[1]);
    const stacked = STACKED_REFERENCE_RE.exec(inner);
    if (stacked) return { kind: "stacked", column: stacked[1] };
    if (inner === INPUTS_DATASET) return { kind: "dataset" };
    return { kind: "widget", name: inner };
  }
  const parsed: ParsedReference = { kind: "input", slot: m[1] === "?" ? null : Number(m[1]) };
  if (m[2] !== undefined) parsed.layer = m[2];
  if (m[3] !== undefined) parsed.column = m[3];
  return parsed;
}

/** The text of a reference to *inner*. */
export function referenceText(inner: string): string {
  return `[!! ${inner} !!]`;
}

/** What stands inside a reference to input *slot*, to one of its layers, or to
 * a column of either. */
export function inputReferenceInner(slot: number | null, column?: string, layer?: string): string {
  return (
    inputName(slot)
    + (layer !== undefined ? `:${layer}` : "")
    + (column !== undefined ? `.${column}` : "")
  );
}

/** Why *reference*, whose inside is *inner*, is refused when it names an input
 * the old way, `input 1` with a space, naming its new spelling; else null.
 * Kept in sync with `legacy_reference_message` in `code_references.py` and
 * the sandbox's `util/input_names.py`. */
export function legacyReferenceMessage(reference: string, inner: string): string | null {
  const m = LEGACY_INPUT_REFERENCE_RE.exec(inner);
  if (!m) return null;
  return (
    `${reference} names an input the old way, which Curio no longer reads. `
    + `Write ${referenceText(`input_${m[1]}${m[2]}`)}: each input circle is its own variable, input_0, input_1, and so on.`
  );
}

/** What stands inside a reference to the selection tag *name*. */
export function selectionReferenceInner(name: string): string {
  return `selection ${name}`;
}

/** What stands inside the scenario chip *chip*: `scenario colors`. */
export function scenarioReferenceInner(chip: ScenarioList): string {
  return `scenario ${chip}`;
}

/** What stands inside the scenario chip of input *slot*: `scenario input_1`,
 * or `scenario input_?` for one whose edge was deleted. */
export function scenarioInputReferenceInner(slot: number | null): string {
  return `scenario ${inputName(slot)}`;
}

/** What stands inside a chip of the field *column* of the dataset `inputs`. */
export function stackedReferenceInner(column: string): string {
  return `inputs.${column}`;
}

/** The data types of a frame the stacking reads as a table, its rows' columns
 * known from its own. Kept in sync with `TABLE_TYPES` in `code_references.py`. */
const TABLE_TYPES = new Set(["dataframe", "geodataframe"]);

/** *input*'s columns as the rows of `inputs` carry them: a GeoDataFrame's
 * geometry is left out, as the stacking leaves it out. */
function stackedColumnsOf(input: InputScope): string[] {
  return (input.columns ?? []).filter((column) => input.dtypes?.[column] !== "geometry");
}

/**
 * The fields of the dataset `inputs` that *inputs* are known to give: the three
 * the stacking adds, then each column of an input whose columns are known, once
 * each, in circle order. Its fields' dtypes are its inputs', each column's
 * distinct ones listed. The `inputs` tag lists these.
 */
export function stackedFields(inputs: readonly InputScope[]): { fields: string[]; dtypes: Record<string, string> } {
  const fields: string[] = [...STACKED_FIELDS];
  const seen: Record<string, string[]> = {};
  for (const input of inputs) {
    if (Array.isArray(input.layers) && input.layers.length > 0) continue;
    for (const column of stackedColumnsOf(input)) {
      if (!fields.includes(column)) fields.push(column);
      const dtype = input.dtypes?.[column];
      if (dtype && !(seen[column] ??= []).includes(dtype)) seen[column].push(dtype);
    }
  }
  const dtypes: Record<string, string> = {};
  for (const [column, kinds] of Object.entries(seen)) dtypes[column] = kinds.join(" or ");
  return { fields, dtypes };
}

/**
 * Every field of the dataset `inputs`, when every input is a table whose
 * columns are known: then a field chip must name one of them. Null otherwise,
 * and a field chip is not checked. Kept in sync with `_known_stacked_fields` in
 * `code_references.py`.
 */
function knownStackedFields(inputs: readonly InputScope[]): string[] | null {
  const known = inputs.every(
    (input) => TABLE_TYPES.has(input.dataType ?? "") && Array.isArray(input.columns) && !Array.isArray(input.layers),
  );
  return known ? stackedFields(inputs).fields : null;
}

/** The first of *inputs* whose scenario label is not known, or undefined. */
const unlabelled = (inputs: readonly InputScope[]) => inputs.find((input) => input.scenario == null);

/** The labels of *inputs*, in circle order: each input's must be known. */
const labelsOf = (inputs: readonly InputScope[]): ScenarioLabel[] =>
  [...inputs].sort((a, b) => a.slot - b.slot).map((input) => input.scenario as ScenarioLabel);

/**
 * The scenarios of *inputs*, each input's label known, as the scenario chips
 * write them: each name once, the boxes in the dataflow's order, then each input
 * from no box, with their colors (`scenarioScale`). `[!! scenario colors !!]`
 * writes this scale when an input comes from a box. The header's swatches show
 * it.
 */
export function scenarioColorScale(inputs: readonly InputScope[]): { domain: string[]; range: string[] } {
  return scenarioScale(scaleLabels(labelsOf(inputs)));
}

/**
 * The color `[!! scenario input_<slot> !!]` writes over *inputs*, each input's
 * label known: its box's, else its grey in `scenarioColorScale`. The header's
 * tag of that chip shows it.
 */
export function scenarioInputColor(slot: number, inputs: readonly InputScope[]): string {
  const label = inputs.find((input) => input.slot === slot)?.scenario as ScenarioLabel;
  if (label.scenario != null) return label.color;
  const { domain, range } = scenarioColorScale(inputs);
  return range[domain.indexOf(label.name)];
}

/**
 * What the scenario chip *parsed* (one that resolves) writes over *inputs*: an
 * input's color (its box's, else its grey in the scale), the names in order,
 * or a scale. With no input from a box the scale is the names alone, so the
 * grammar's own palette colors them. Kept in sync with `_scenario_value` in
 * `code_references.py`.
 */
function scenarioValue(parsed: Extract<ParsedReference, { kind: "scenario" }>, inputs: readonly InputScope[]): WidgetValue {
  if (parsed.chip === "input") return scenarioInputColor(parsed.slot as number, inputs);
  const { domain, range } = scenarioColorScale(inputs);
  if (parsed.chip === "order") return domain;
  if (!anyFromABox(labelsOf(inputs))) return { domain } as unknown as WidgetValue;
  const scale = { domain, range: parsed.chip === "text_colors" ? range.map(tableTextColor) : range };
  return scale as unknown as WidgetValue;
}

/** Whether *name* can ride a layer reference and read back as itself. */
export function isReferenceableLayer(name: string): boolean {
  return isReferenceableColumn(name) && !name.includes(".");
}

/** Whether *name* can ride a column reference and read back as itself. */
export function isReferenceableColumn(name: string): boolean {
  return name !== "" && name.trim() === name && !/[\r\n]/.test(name) && !name.includes("!!]");
}

export function findReferences(code: string): CodeReference[] {
  const re = new RegExp(REFERENCE_PATTERN, "g");
  const out: CodeReference[] = [];
  let match: RegExpExecArray | null;
  while ((match = re.exec(code)) !== null) {
    out.push({ start: match.index, end: match.index + match[0].length, inner: match[1] });
  }
  return out;
}

/** Where each reference sits: in code, in a comment, or in a string literal.
 * In a `document`, an input's or a layer's chip that is alone in a value's
 * quotes is that value, and not text (documentCall). */
export function referenceContexts(code: string, refs: CodeReference[], language: CodeLanguage): ReferenceContext[] {
  const contexts: ReferenceContext[] = [];
  let state: "code" | "comment" | "block" | "string" = "code";
  let quote = "";
  let i = 0;
  let r = 0;
  const current = (): ReferenceContext =>
    state === "string" ? { kind: "string", quote } : state === "code" ? { kind: "code" } : { kind: "comment" };

  while (i < code.length || r < refs.length) {
    if (r < refs.length && i >= refs[r].start) {
      contexts.push(current());
      i = Math.max(i, refs[r].end);
      r += 1;
      continue;
    }
    if (i >= code.length) break;
    const ch = code[i];
    if (state === "code") {
      if (language === "python" && ch === "#") {
        state = "comment";
      } else if (language === "javascript" && code.startsWith("//", i)) {
        state = "comment";
        i += 2;
        continue;
      } else if (language === "javascript" && code.startsWith("/*", i)) {
        state = "block";
        i += 2;
        continue;
      } else if (ch === '"' || (!isJson(language) && (ch === "'" || (language === "javascript" && ch === "`")))) {
        if (language === "python" && code.startsWith(ch.repeat(3), i)) {
          quote = ch.repeat(3);
          state = "string";
          i += 3;
          continue;
        }
        quote = ch;
        state = "string";
      }
    } else if (state === "comment") {
      if (ch === "\n") state = "code";
    } else if (state === "block") {
      if (code.startsWith("*/", i)) {
        state = "code";
        i += 2;
        continue;
      }
    } else {
      if (ch === "\\") {
        i += 2;
        continue;
      }
      if (quote.length === 3) {
        if (code.startsWith(quote, i)) {
          state = "code";
          i += 3;
          continue;
        }
      } else if (ch === quote) {
        state = "code";
      } else if (ch === "\n" && quote !== "`") {
        // An unterminated one-line string ends with its line.
        state = "code";
      }
    }
    i += 1;
  }
  if (language !== "document") return contexts;
  return contexts.map((context, at) => (isWholeInput(code, refs[at]) ? { kind: "code" } : context));
}

/** Whether *ref*, in a document, is a value of its own between quotes that
 * names an input or a layer: `"beds": "[!! input_1 !!]"`. */
function isWholeInput(code: string, ref: CodeReference): boolean {
  const parsed = parseReference(ref.inner);
  return (
    parsed.kind === "input"
    && parsed.column === undefined
    && code[ref.start - 1] === '"'
    && code[ref.end] === '"'
    && !/^\s*:/.test(code.slice(ref.end + 1))
  );
}

/**
 * *spec*, a JSON document, with each chip that stands outside a string held by
 * a string of its own text, so a reader that wants only the document's shape
 * (what an Autark document declares, `utils/autkSpecKind`) can parse it before
 * its chips are resolved: `"color": [!! scenario input_1 !!]` or
 * `"scale": [!! scenario colors !!]` is no JSON until then. A chip inside a
 * string is JSON already and is left as written. Kept in sync with
 * `with_chip_placeholders` in `code_references.py`.
 */
export function withChipPlaceholders(spec: string): string {
  const refs = findReferences(spec);
  if (refs.length === 0) return spec;
  const contexts = referenceContexts(spec, refs, "json");
  let out = "";
  let last = 0;
  refs.forEach((ref, i) => {
    if (contexts[i].kind === "string") return;
    out += spec.slice(last, ref.start) + JSON.stringify(spec.slice(ref.start, ref.end));
    last = ref.end;
  });
  return out + spec.slice(last);
}

/** *value* as a literal of *language*. */
export function widgetLiteral(value: WidgetValue | undefined, language: CodeLanguage): string {
  if (value === null || value === undefined) return language === "python" ? "None" : "null";
  if (typeof value === "boolean") {
    if (language === "python") return value ? "True" : "False";
    return value ? "true" : "false";
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return language === "python" ? "None" : "null";
    return String(value);
  }
  if (typeof value === "string") return JSON.stringify(value);
  if (Array.isArray(value)) {
    return "[" + (value as WidgetValue[]).map((v) => widgetLiteral(v, language)).join(", ") + "]";
  }
  if (typeof value === "object") {
    // A location's {"lat": ..., "lon": ...}: a dict in Python, an object in
    // JavaScript and JSON.
    return (
      "{" +
      Object.entries(value as unknown as Record<string, WidgetValue>)
        .map(([k, v]) => JSON.stringify(k) + ": " + widgetLiteral(v, language))
        .join(", ") +
      "}"
    );
  }
  return JSON.stringify(value);
}

function textOf(value: WidgetValue | undefined, language: CodeLanguage): string {
  return typeof value === "string" ? value : widgetLiteral(value, language);
}

function escapeFor(text: string, context: ReferenceContext, language: CodeLanguage): string {
  if (context.kind === "comment") return text.split("\r\n").join(" ").split("\n").join(" ");
  if (context.kind === "code") return text;
  if (isJson(language)) return JSON.stringify(text).slice(1, -1);
  const quote = context.quote;
  let out = text.split("\\").join("\\\\");
  if (quote === "`") return out.split("`").join("\\`").split("${").join("\\${");
  if (quote.length === 3) return out.split(quote[0]).join("\\" + quote[0]);
  out = out.split(quote).join("\\" + quote);
  return out.split("\n").join("\\n").split("\r").join("\\r");
}

/** Why *reference* fails: input *slot* has no layer *layer*. It names the
 * layers the input has. The resolver says it when the layers are known, and
 * the sandbox's `curio_layer` says the same of a layer reference when the node
 * runs. Kept in sync with `missing_layer_message` in `code_references.py`. */
export function missingLayerMessage(reference: string, slot: number, layer: string, names: string[]): string {
  const has = names.length > 0 ? `Its layers are ${names.join(", ")}.` : "It carries no named layers.";
  return `${reference}: input_${slot} has no layer ${layer}. ${has}`;
}

/** Why *reference*, which asks for a layer by its kind, is refused anywhere but
 * in an Autark document. Kept in sync with `kind_elsewhere_message` in
 * `code_references.py`. */
const kindElsewhereMessage = (reference: string): string =>
  `${reference}: only an Autark document can ask for a layer by its kind. Name the layer.`;

/** *text* as a reference standing in *context* writes it. */
function writeText(text: string, context: ReferenceContext, language: CodeLanguage): string {
  return context.kind === "code" ? widgetLiteral(text, language) : escapeFor(text, context, language);
}

/** Where a reference stands in a Vega-Lite spec: whether Vega-Lite reads a
 * text there as a field name (`text`), and, for a reference that is a whole
 * value, whether it reads each text of a list there as one (`items`). */
interface FieldPlace {
  text: boolean;
  items: boolean;
}

/** What an object of a Vega-Lite spec is, where that decides which of its
 * keys hold fields: a transform (an item of `transform`), a lookup's `from`,
 * a parameter (an item of `params`) or its `select`, an encoding's
 * `aggregate`, or a `repeat` mapping. */
type FieldHolder = "transform" | "lookup" | "param" | "select" | "aggregate" | "repeat" | null;

/** The transforms whose own key holds the field they read. */
const TRANSFORM_FIELD_KEYS = new Set(["pivot", "lookup", "impute", "stack", "density", "loess", "regression", "quantile"]);
/** The lists of fields a transform reads. */
const TRANSFORM_FIELD_LISTS = new Set(["groupby", "fold", "flatten"]);

const hasKey = (holder: Record<string, unknown>, key: string) => Object.prototype.hasOwnProperty.call(holder, key);

/**
 * Whether Vega-Lite reads a text at *key* of *holder*, an object that is
 * *kind*, as a field name; *item* for a text that is an item of a list there.
 * The keys Vega-Lite's schema types as a field name, but an output's `as`,
 * which names a new column as it is written; and a transform's `lookup` and a
 * `repeat`'s lists, which Vega-Lite reads as fields too. A key that is a field
 * only in one transform counts in that one: `extent` beside `param`, `value`
 * beside `pivot`, `key` beside `impute`, and `on` beside `loess` or
 * `regression`, where a parameter's `on` is an event. Kept in sync with
 * `_is_vega_field` in `code_references.py`.
 */
function isVegaField(holder: Record<string, unknown>, kind: FieldHolder, key: string, item: boolean): boolean {
  if (item) {
    if (kind === "transform") return TRANSFORM_FIELD_LISTS.has(key);
    if (kind === "lookup" || kind === "select") return key === "fields";
    if (kind === "repeat") return key === "row" || key === "column" || key === "layer";
    return key === "repeat";
  }
  if (key === "field") return true;
  if (kind === "transform") {
    if (TRANSFORM_FIELD_KEYS.has(key)) return true;
    if (key === "extent") return hasKey(holder, "param");
    if (key === "value") return hasKey(holder, "pivot");
    if (key === "key") return hasKey(holder, "impute");
    if (key === "on") return hasKey(holder, "loess") || hasKey(holder, "regression");
    return false;
  }
  if (kind === "lookup") return key === "key";
  if (kind === "aggregate") return key === "argmax" || key === "argmin";
  return false;
}

/** What the object at *key* of *holder*, an object that is *kind*, is; *item*
 * for an object that is an item of a list there. */
function fieldHolderAt(holder: Record<string, unknown>, kind: FieldHolder, key: string, item: boolean): FieldHolder {
  if (item) {
    if (key === "transform") return "transform";
    if (key === "params") return "param";
    return null;
  }
  if (key === "from" && kind === "transform" && hasKey(holder, "lookup")) return "lookup";
  if (key === "select" && kind === "param") return "select";
  if (key === "aggregate") return "aggregate";
  if (key === "repeat") return "repeat";
  return null;
}

/** The keys whose values hold rows or the author's own notes, never a field:
 * a `field` there is a value. Kept in sync with `_NOT_SPEC_KEYS` in
 * `code_references.py`. */
const NOT_SPEC_KEYS = new Set(["data", "datasets", "usermeta"]);

/** How deep a Vega-Lite spec's objects and lists may nest, its rows and notes
 * included, for its places to be read; a deeper spec writes its names as they
 * are. Kept in sync with `_MAX_SPEC_DEPTH` in `code_references.py`. */
const MAX_SPEC_DEPTH = 100;

/** How many objects and lists *spec* nests, itself counted as one, measured
 * without recursion and no further than past *limit*. Kept in sync with
 * `_spec_depth` in `code_references.py`. */
function specDepth(spec: unknown, limit: number): number {
  let deepest = 0;
  const stack: [unknown, number][] = [[spec, 1]];
  while (stack.length > 0) {
    const [node, depth] = stack.pop() as [unknown, number];
    if (node === null || typeof node !== "object") continue;
    if (depth > deepest) deepest = depth;
    if (deepest > limit) break;
    const children = Array.isArray(node) ? node : Object.values(node as Record<string, unknown>);
    for (const child of children) {
      if (child !== null && typeof child === "object") stack.push([child, depth + 1]);
    }
  }
  return deepest;
}

/** The first and last code points of Unicode's private use area. */
const PRIVATE_USE_FIRST = 0xe000;
const PRIVATE_USE_LAST = 0xf8ff;

/**
 * Two characters of Unicode's private use area that *code* holds neither as
 * they are nor as a JSON escape, to stand around a reference's number while
 * the spec is read for its places; null when it holds every pair. Kept in sync
 * with `_place_marks` in `code_references.py`.
 */
function placeMarks(code: string): [string, string] | null {
  const lower = code.toLowerCase();
  const escape = String.fromCharCode(92) + "u";
  const free = (point: number) =>
    !code.includes(String.fromCharCode(point)) && !lower.includes(escape + point.toString(16));
  for (let point = PRIVATE_USE_FIRST; point < PRIVATE_USE_LAST; point += 2) {
    if (free(point) && free(point + 1)) return [String.fromCharCode(point), String.fromCharCode(point + 1)];
  }
  return null;
}

/**
 * Where each of *refs* (in *contexts*) stands in the Vega-Lite spec *code*.
 * The spec is read as JSON with each reference replaced by a mark, its number
 * between two characters the spec's text does not hold (`placeMarks`): a text
 * of its own where the reference is a value, a run of a string where it is
 * inside one. Each mark is found where the spec holds it, outside the rows and
 * notes of `NOT_SPEC_KEYS`. A spec that does not read as JSON, or nests deeper
 * than `MAX_SPEC_DEPTH`, holds no field. Kept in sync with
 * `_vega_field_places` in `code_references.py`.
 */
function vegaFieldPlaces(code: string, refs: CodeReference[], contexts: ReferenceContext[]): FieldPlace[] {
  const unplaced = () => refs.map(() => ({ text: false, items: false }));
  const marks = placeMarks(code);
  if (marks === null) return unplaced();
  const [open, close] = marks;
  const markRe = new RegExp(open + "([0-9]+)" + close, "g");
  let marked = "";
  let last = 0;
  refs.forEach((ref, index) => {
    const mark = open + index + close;
    marked += code.slice(last, ref.start) + (contexts[index].kind === "code" ? `"${mark}"` : mark);
    last = ref.end;
  });
  marked += code.slice(last);
  let spec: unknown;
  try {
    spec = JSON.parse(marked);
  } catch {
    return unplaced();
  }
  if (specDepth(spec, MAX_SPEC_DEPTH) > MAX_SPEC_DEPTH) return unplaced();
  const places = unplaced();
  const place = (text: string, field: boolean, items: boolean) => {
    for (const match of text.matchAll(markRe)) {
      const found = places[Number(match[1])];
      if (found === undefined) continue;
      found.text = field;
      // Only a reference that is the whole value can hold a list.
      found.items = match[0] === text && items;
    }
  };
  // The spec nests no deeper than MAX_SPEC_DEPTH, so neither does this walk.
  const visit = (node: unknown, kind: FieldHolder) => {
    if (Array.isArray(node)) {
      for (const item of node) visit(item, null);
      return;
    }
    if (node === null || typeof node !== "object") return;
    const holder = node as Record<string, unknown>;
    for (const [key, value] of Object.entries(holder)) {
      if (NOT_SPEC_KEYS.has(key)) continue;
      if (typeof value === "string") {
        place(value, isVegaField(holder, kind, key, false), isVegaField(holder, kind, key, true));
      } else if (Array.isArray(value)) {
        for (const item of value) {
          if (typeof item === "string") place(item, isVegaField(holder, kind, key, true), false);
          else if (!Array.isArray(item)) visit(item, fieldHolderAt(holder, kind, key, true));
          else visit(item, null);
        }
      } else {
        visit(value, fieldHolderAt(holder, kind, key, false));
      }
    }
  };
  visit(spec, null);
  return places;
}

/** *value*, a reference's value standing on its own at *place*, as it is
 * written there: a text Vega-Lite reads as a field escaped, and each text of a
 * list whose texts it reads as fields. */
function fieldValue(value: WidgetValue | undefined, place: FieldPlace): WidgetValue | undefined {
  if (typeof value === "string") return place.text ? vegaFieldName(value) : value;
  if (Array.isArray(value) && place.items) {
    return (value as WidgetValue[]).map((item) => (typeof item === "string" ? vegaFieldName(item) : item)) as WidgetValue;
  }
  return value;
}

/**
 * Whether *input* is one frame that lists no layers, which a layer reference
 * reads whatever it names (#761). In code `curio_layer` looks at the value when
 * the node runs. A spec is written before the run, so the input's data type
 * decides, which the input carries before any of its columns is read. Kept in
 * sync with `_is_one_frame_input` in `code_references.py`.
 */
function isOneFrameInput(input: InputScope): boolean {
  return !Array.isArray(input.layers) && ONE_FRAME_TYPES.has(input.dataType ?? "");
}

/**
 * The layers *input* is known to carry, by name: the ones it lists, or the one
 * frame its value names, with the input's columns; null when it names none.
 * A layer reference must name one of them, as `curio_layer` requires. Kept in
 * sync with `_known_layers` in `code_references.py`.
 */
function knownLayers(input: InputScope): LayerScope[] | null {
  if (Array.isArray(input.layers)) return input.layers;
  if (input.layerName !== undefined) {
    return [{ name: input.layerName, columns: input.columns, dtypes: input.dtypes }];
  }
  return null;
}

/** Why the scenario chip *reference* (*parsed*) cannot be written over
 * *inputs*, standing in *context*, or null. Kept in sync with
 * `_scenario_problem` in `code_references.py`. */
function scenarioProblem(
  reference: string,
  parsed: Extract<ParsedReference, { kind: "scenario" }>,
  inputs: readonly InputScope[],
  context: ReferenceContext,
  language: CodeLanguage,
): string | null {
  if (language !== "json") return `${reference} is for a Vega-Lite or Autark spec, not for code.`;
  if (parsed.chip === null) {
    return `${reference} names no scenario chip. The scenario chips are scenario colors, scenario text_colors, `
      + "scenario order and scenario input_<k>.";
  }
  if (parsed.chip === "input") {
    const slot = parsed.slot;
    if (slot === null) {
      return `${reference}: the edge for this input was deleted. Write scenario input_<k> for a circle that has one.`;
    }
    const input = inputs.find((i) => i.slot === slot);
    if (input === undefined) {
      return `${reference}: input_${slot} has no edge. Connect one to that circle, `
        + "or write scenario input_<k> for a circle that has one.";
    }
    if (input.scenario == null) return `${reference}: the scenario box input_${slot} comes from is not known here.`;
    return null;
  }
  if (context.kind !== "code") {
    const what = parsed.chip === "order" ? "a list of names" : "a scale";
    return `${reference} is ${what}, not text. Use it outside quotes.`;
  }
  const unknown = unlabelled(inputs);
  if (unknown) return `${reference}: the scenario box input_${unknown.slot} comes from is not known here.`;
  return null;
}

/** Why the chip of the dataset `inputs`, *reference*, cannot be written over
 * *inputs*, or null: it is for a spec, never for code, and a node with no
 * input has nothing to stack. Kept in sync with `_dataset_problem` in
 * `code_references.py`. */
function datasetProblem(reference: string, inputs: readonly InputScope[], language: CodeLanguage): string | null {
  if (language !== "json") return `${reference} is for a Vega-Lite spec, not for code.`;
  if (inputs.length === 0) return `${reference}: this node has no input to stack. Connect one to an input circle.`;
  return null;
}

/** What *value* is, in the words a picked widget's refusal says it. Kept in
 * sync with `_kind_of` in `code_references.py`. */
function kindOf(value: unknown): string {
  if (value === null || value === undefined) return "nothing";
  if (typeof value === "boolean") return "true or false";
  if (typeof value === "number") return "a number";
  if (Array.isArray(value)) return "a list";
  if (typeof value === "object") return "a dict";
  return "a value";
}

/** The values a picked widget's choices answer, quoted, as one text. */
function choiceList(choices: PickedChoices): string {
  const quoted = Object.keys(choices).map((key) => JSON.stringify(key));
  return quoted.length === 1 ? quoted[0] : `${quoted.slice(0, -1).join(", ")} and ${quoted[quoted.length - 1]}`;
}

/** What a run refuses while the input that picks *widget* holds no value
 * yet. Kept in sync with `picked_waits_message` in `code_references.py`. */
export function pickedWaitsMessage(reference: string, widget: WidgetDef, slot: number): string {
  return `${reference}: ${widget.label || widget.name} is picked by ${widget.options?.pickedBy}, and input_${slot} has no value yet. Run the node that feeds it first.`;
}

const hasOwn = (holder: object, key: string) => Object.prototype.hasOwnProperty.call(holder, key);

/**
 * The choice of *widget*, a dataset widget an input picks, that the value on
 * its input picks (`{ id }`), or why none can be picked (`{ problem }`).
 * *inputs* are the node's wired circles, each with its value once read. Kept
 * in sync with `_picked` in `code_references.py`.
 */
export function pickedDataset(
  reference: string,
  widget: WidgetDef,
  inputs: readonly InputScope[],
  language: CodeLanguage,
): { id: string; problem: null } | { id: null; problem: string } {
  const label = widget.label || widget.name;
  const by = widget.options?.pickedBy;
  if (!runsAsPython(language)) {
    return { id: null, problem: `${reference}: ${label} is picked by ${by}, and only a Python node's code reads it.` };
  }
  const problem = gonePick(widget) ?? pickProblem(widget);
  if (problem !== null) return { id: null, problem: `${reference}: ${problem}` };
  const { slot, key } = pickedBy(widget)!;
  const choices = pickedChoices(widget);
  const input = inputs.find((i) => i.slot === slot);
  if (input === undefined) {
    return { id: null, problem: `${reference}: ${label} is picked by ${by}, and input_${slot} has no edge. Connect one to that circle.` };
  }
  const kind = (input.dataType ?? "").toLowerCase();
  if (TABLE_TYPES.has(kind) || kind === "raster") {
    const what = kind === "raster" ? "a raster" : "a table";
    return { id: null, problem: `${reference}: ${label} is picked by ${by}, and input_${slot} holds ${what}, not a text.` };
  }
  if (!hasOwn(input, "value")) return { id: null, problem: pickedWaitsMessage(reference, widget, slot) };
  let value = input.value;
  if (key !== null) {
    if (value === null || typeof value !== "object" || Array.isArray(value) || !hasOwn(value, key)) {
      return { id: null, problem: `${reference}: ${label} is picked by ${by}, and input_${slot} holds no ${key}.` };
    }
    value = (value as Record<string, unknown>)[key];
  }
  if (typeof value !== "string") {
    return {
      id: null,
      problem: `${reference}: ${label} is picked by ${by}, which holds ${kindOf(value)}, not a text. Its choices are ${choiceList(choices)}.`,
    };
  }
  if (!hasOwn(choices, value)) {
    return {
      id: null,
      problem: `${reference}: ${label} has no choice for ${JSON.stringify(value)}, the value of ${by}. Its choices are ${choiceList(choices)}.`,
    };
  }
  return { id: choices[value], problem: null };
}

/** *widgets* as their controls show them: each dataset widget an input picks
 * holding the dataset its input's value picks, or nothing until it can be
 * picked, and each menu with its choices, what is said of a pick they lack, and
 * a note unless *notes* is false (`withMenu`). Never saved: a run picks again
 * from what its input holds. */
export function withPickedValues(
  widgets: readonly WidgetDef[],
  inputs: readonly InputScope[],
  notes = true,
): WidgetDef[] {
  return widgets.map((widget) =>
    widget.type === "dataset" && isPicked(widget)
      ? { ...widget, value: pickedDataset("", widget, inputs, "python").id ?? "" }
      : withMenu(widget, inputs, notes, true),
  );
}

/**
 * The texts *widget*, a menu, lists: those *input* holds, in their order, each
 * once, the empty ones left out. No choices, and why, when a menu takes none of
 * what it holds, and neither while nobody has read it. Kept in sync with
 * `menu_choices` in `code_references.py`.
 */
export function menuChoices(
  widget: WidgetDef,
  input: InputScope,
): { choices: string[] | null; problem: string | null } {
  const { key } = choicesFrom(widget)!;
  const none = (what: string) => ({ choices: null, problem: `${sourceOf(input)} hands on ${what}` });
  const kind = (input.dataType ?? "").toLowerCase();
  if (kind === "outputs" || input.several) {
    return none("several values. A menu takes one list of texts: connect a node "
      + "that hands on that list alone, or a dict with the list under a key.");
  }
  if (TABLE_TYPES.has(kind) || kind === "raster") {
    return none(`${kind === "raster" ? "a raster" : "a table"}. A menu takes a list of texts.`);
  }
  if (!hasOwn(input, "value")) {
    return input.unreadable
      ? { choices: null, problem: `The list of ${sourceOf(input)} could not be read. Run ${sourceOf(input)} again.` }
      : { choices: null, problem: null };
  }
  let value = input.value;
  if (key !== null) {
    if (value === null || typeof value !== "object" || Array.isArray(value) || !hasOwn(value, key)) {
      return none(`no ${key}. A menu takes a list of texts.`);
    }
    value = (value as Record<string, unknown>)[key];
  }
  if (!Array.isArray(value)) {
    return none(`${typeof value === "string" ? "a text" : kindOf(value)}. A menu takes a list of texts.`);
  }
  const choices = new Set<string>();
  for (const item of value) {
    if (typeof item === "string") {
      if (/[^ \t\r\n]/.test(item)) choices.add(item);
    } else if (item != null && !Number.isNaN(item)) {
      return none(typeof item === "number"
        ? `numbers. A menu takes texts: hand on str(${widget.name}) for each.`
        : `a list that holds ${kindOf(item)}. A menu takes texts.`);
    }
  }
  if (choices.size === 0) return none("an empty list, so there is nothing to pick.");
  if (choices.size > MAX_MENU_CHOICES) {
    return none(`${counted(choices.size)} texts. A menu takes at most ${counted(MAX_MENU_CHOICES)}: hand on fewer.`);
  }
  return { choices: [...choices], problem: null };
}

const counted = (n: number) => n.toLocaleString("en-US");

/** What the node on *input* is called, else the input's own name. */
const sourceOf = (input: InputScope) => input.label ?? inputName(input.slot);

/** What is said of the pick of *widget*, a menu, that *choices*, the list of
 * *input*, lack, or null. */
function goneFromList(widget: WidgetDef, input: InputScope, choices: readonly string[] | null): string | null {
  const pick = effectiveValue(widget);
  if (choices === null || pick === "" || choices.includes(pick as string)) return null;
  return `${widget.label || widget.name}: ${JSON.stringify(pick)} is not in the list of ${sourceOf(input)} now. Pick another.`;
}

/**
 * Why a run stops at *widget*, a menu, or null: its pick must be in the list
 * its input holds, once somebody has read it. Its words name the widget and
 * the node the list comes from. Kept in sync with `_menu_problem`.
 */
function menuProblem(widget: WidgetDef, inputs: readonly InputScope[], language: CodeLanguage): string | null {
  const label = widget.label || widget.name;
  const from = widget.options?.choicesFrom;
  if (!runsAsPython(language)) return `${label} takes its choices from ${from}, and only a Python node's code reads it.`;
  if (isGoneInput(from)) {
    return `${label} takes its choices from ${from}, and the edge for this input was deleted. `
      + "Edit the widget to take them from another input.";
  }
  const wrong = menuDefinitionProblem(widget);
  if (wrong !== null) return `${label}: ${wrong}`;
  const { slot } = choicesFrom(widget)!;
  const input = inputs.find((i) => i.slot === slot);
  if (input === undefined) {
    return `${label} takes its choices from ${from}, and input_${slot} has no edge. Connect one to that circle.`;
  }
  const { choices, problem } = menuChoices(widget, input);
  const pick = effectiveValue(widget);
  if (choices === null || choices.includes(pick as string)) return problem;
  if (pick === "") {
    const which = choices.length === 1 ? "its one choice" : `one of its ${counted(choices.length)} choices`;
    return `${label}: nothing is picked yet. Pick ${which}.`;
  }
  return goneFromList(widget, input, choices);
}

/** *widget*, when it is a menu, with its choices as its control draws them,
 * from what its input holds, and, with *notes*, the node to run for them or how
 * old they are, and, *alone*, with no list of problems beside it, what is said
 * of a pick they lack. Any other widget is kept as it is. */
export function withMenu(widget: WidgetDef, inputs: readonly InputScope[], notes = true, alone = false): WidgetDef {
  if (!isMenu(widget)) return widget;
  const address = choicesFrom(widget);
  const input = inputs.find((i) => i.slot === address?.slot);
  const { choices, problem } = input ? menuChoices(widget, input) : { choices: null, problem: null };
  const menu: Menu = { choices, note: null };
  if (alone && input) menu.gone = goneFromList(widget, input, choices);
  if (notes && input && problem === null && !input.reading) {
    const source = sourceOf(input);
    if (choices === null) {
      menu.note = effectiveValue(widget) === "" ? `Run ${source}, then pick one.` : `Run ${source} to see the choices.`;
    } else if (input.outOfDate) {
      menu.note = `From the last run of ${source}, which has changed since`;
    }
  }
  return { ...widget, menu };
}

/** Whether *problem* is only a dataset widget of *scope* waiting for its
 * data: an empty one, or one whose input holds no value yet to pick its
 * dataset by. A node that has not been given its data, not code at fault. A
 * run still refuses it; the editor draws its chip as any other and the
 * Widgets tab leaves it out of its list, where the widget itself says what to
 * drop. */
export function waitsForData(problem: { reference: string; message: string }, scope: ReferenceScope): boolean {
  return scope.widgets.some((w) => {
    if (w.type !== "dataset") return false;
    if (isPicked(w)) {
      const address = pickedBy(w);
      return address !== null && problem.message === pickedWaitsMessage(problem.reference, w, address.slot);
    }
    return effectiveValue(w) === "" && problem.message === emptyDatasetMessage(problem.reference, w);
  });
}

/** Why *reference* cannot be resolved in *scope*, standing in *context*, or null. */
export function referenceProblem(
  reference: string,
  inner: string,
  scope: ReferenceScope,
  context: ReferenceContext,
  language: CodeLanguage,
): string | null {
  const legacy = legacyReferenceMessage(reference, inner);
  if (legacy !== null) return legacy;
  const parsed = parseReference(inner);
  if (parsed.kind === "input") {
    if (language !== "json" && asksByKind(parsed.layer ?? "")) return kindElsewhereMessage(reference);
    if (parsed.slot === null) {
      return `${reference}: the edge for this input was deleted. Drag one of this node's input chips here.`;
    }
    const mayLack = language === "json" && (scope.mayStayEmpty ?? []).includes(parsed.slot);
    const input = scope.inputs.find((i) => i.slot === parsed.slot);
    if (input === undefined) {
      if (mayLack) return null;
      return `${reference}: input_${parsed.slot} has no edge. Connect one to that circle, or drag one of this node's input chips here.`;
    }
    if (parsed.layer !== undefined) {
      const layers = knownLayers(input);
      const name = layerAskedFor(parsed.layer, (layers ?? []).map((l) => l.name));
      const layer = layers?.find((l) => l.name === name);
      if (layers !== null && layer === undefined) {
        return mayLack ? null : missingLayerMessage(reference, parsed.slot, parsed.layer, layers.map((l) => l.name));
      }
      // An input of one frame (no list of layers) is that layer: its columns
      // are the frame's.
      const columns = layer ? layer.columns : layers === null ? input.columns : undefined;
      if (parsed.column !== undefined && Array.isArray(columns) && !columns.includes(parsed.column)) {
        return `${reference}: layer ${parsed.layer} of input_${parsed.slot} has no column ${parsed.column}.`;
      }
      if (parsed.column === undefined && language !== "json" && context.kind !== "code") {
        return `${reference} is an input, not text. Use it outside quotes and comments.`;
      }
      return null;
    }
    if (parsed.column === undefined) {
      if (language === "json") {
        if (Array.isArray(input.layers) && input.layers.length > 1 && !input.namesOne) {
          const names = input.layers.map((l) => l.name).join(", ");
          return `${reference}: input_${parsed.slot} carries several layers (${names}). Drag one of its layer chips here.`;
        }
        return null;
      }
      if (context.kind !== "code") {
        return `${reference} is an input, not text. Use it outside quotes and comments.`;
      }
      return null;
    }
    if (Array.isArray(input.columns) && !input.columns.includes(parsed.column)) {
      return `${reference}: input_${parsed.slot} has no column ${parsed.column}.`;
    }
    return null;
  }
  if (parsed.kind === "selection") {
    if (!WIDGET_NAME_RE.test(parsed.name)) {
      return `${reference} does not name a selection tag. Selection tag names are letters, digits and underscores.`;
    }
    const tag = (scope.selections ?? []).find((t) => t.name === parsed.name);
    if (tag === undefined) {
      return scope.widgetsTab === false
        ? `${reference}: this node has no selection tag named ${parsed.name}, and no Widgets tab to add one in.`
        : `${reference}: this node has no selection tag named ${parsed.name}. Add it in the Widgets tab.`;
    }
    if (isOverCap(tag)) return `${reference}: ${overCapText(selectionSize(tag))}`;
    return null;
  }
  if (parsed.kind === "scenario") return scenarioProblem(reference, parsed, scope.inputs, context, language);
  if (parsed.kind === "dataset") return datasetProblem(reference, scope.inputs, language);
  if (parsed.kind === "stacked") {
    if (language !== "json") return `${reference} is for a Vega-Lite spec, not for code.`;
    const fields = knownStackedFields(scope.inputs);
    if (fields !== null && !fields.includes(parsed.column)) {
      return `${reference}: the dataset inputs has no field ${parsed.column}.`;
    }
    return null;
  }
  if (inner.includes("$")) {
    return scope.widgetsTab === false
      ? `${reference} is an old widget marker. This node has no Widgets tab to add the widget in: write its value in the code.`
      : `${reference} is an old widget marker. Add the widget in the node's Widgets tab and drag its tag into the code.`;
  }
  if (!WIDGET_NAME_RE.test(inner)) {
    return `${reference} does not name a widget. Widget names are letters, digits and underscores.`;
  }
  const widget = scope.widgets.find((w) => w.name === inner);
  if (widget === undefined) {
    return scope.widgetsTab === false
      ? `${reference}: this node has no widget named ${inner}, and no Widgets tab to add one in. Read the value from an input, or write it in the code.`
      : `${reference}: this node has no widget named ${inner}. Add it in the Widgets tab.`;
  }
  // A dataset widget an input picks names the dataset that input's value
  // picks; text that only mentions it, in a comment or a string, writes ""
  // when none can be picked yet, as an empty one does.
  if (widget.type === "dataset" && isPicked(widget)) {
    return context.kind === "code" ? pickedDataset(reference, widget, scope.inputs, language).problem : null;
  }
  // A menu's pick is refused in a text and a comment too, once its list is
  // known and lacks it: a pick outside the list is written nowhere.
  if (isMenu(widget)) return menuProblem(widget, scope.inputs, language);
  // An empty dataset widget names no dataset for the code to load; text
  // that only mentions it, in a comment or a string, still writes "".
  if (widget.type === "dataset" && context.kind === "code" && effectiveValue(widget) === "") {
    return emptyDatasetMessage(reference, widget);
  }
  return null;
}

/** What a reference without a problem writes, standing in *context*, and at
 * *place* in a Vega-Lite spec (*vega*). */
function resolvedText(
  inner: string,
  scope: ReferenceScope,
  context: ReferenceContext,
  language: CodeLanguage,
  place?: FieldPlace,
  vega = false,
): string {
  const named = (name: string) => (place?.text ? vegaFieldName(name) : name);
  const parsed = parseReference(inner);
  if (parsed.kind === "input") {
    if (parsed.column !== undefined) return writeText(named(parsed.column), context, language);
    const position = scope.inputs.findIndex((i) => i.slot === parsed.slot);
    if (language === "json") {
      const input = position < 0 ? undefined : scope.inputs[position];
      // A spec reads a layer by its name, and an input, or the one frame it
      // carries, by the name the input is read by. An Autark document asks for
      // what only its run finds.
      const mayLack = (scope.mayStayEmpty ?? []).includes(parsed.slot ?? -1);
      const isOneFrame = input !== undefined && isOneFrameInput(input);
      if (input === undefined || (parsed.layer !== undefined
        && (asksByKind(parsed.layer) || (mayLack && (!isOneFrame || input.layerName !== undefined))))) {
        return writeText(askedText(position, mayLack, parsed.layer), context, language);
      }
      const layer = isOneFrame ? undefined : parsed.layer;
      const table = layer === undefined || vega ? layer : nameOnCircle(layer, position, scope.inputs.length);
      return writeText(named(table ?? inputTableName(position)), context, language);
    }
    if (parsed.layer !== undefined) return layerCall(parsed.slot, parsed.layer, language);
    return inputName(parsed.slot);
  }
  // A field of inputs is written as a column is: its name. The dataset itself
  // is its name too, which no place reads as a field.
  if (parsed.kind === "stacked") return writeText(named(parsed.column), context, language);
  if (parsed.kind === "dataset") return writeText(INPUTS_DATASET, context, language);
  const widgetValue = (widget: WidgetDef): WidgetValue =>
    // A dataset widget an input picks writes the dataset its value picks.
    widget.type === "dataset" && isPicked(widget)
      ? pickedDataset("", widget, scope.inputs, language).id ?? ""
      : effectiveValue(widget);
  const value =
    parsed.kind === "scenario"
      ? scenarioValue(parsed, scope.inputs)
      : parsed.kind === "selection"
        ? ((scope.selections ?? []).find((t) => t.name === parsed.name) as SelectionTag).ids as WidgetValue
        : widgetValue(scope.widgets.find((w) => w.name === parsed.name) as WidgetDef);
  if (context.kind === "code") return widgetLiteral(place ? fieldValue(value, place) : value, language);
  return escapeFor(named(textOf(value, language)), context, language);
}

/** *code* with every reference replaced, and what could not be replaced. A
 * reference with a problem is left as written. *grammar* is the grammar of a
 * JSON document: in a Vega-Lite spec (`VEGA_LITE`), a reference where
 * Vega-Lite reads a field name writes each name escaped (`vegaFieldName`). */
export function resolveReferences(
  code: string,
  scope: ReferenceScope,
  language: CodeLanguage,
  grammar?: string | null,
): { code: string; problems: ReferenceProblem[] } {
  const refs = findReferences(code);
  if (refs.length === 0) return { code, problems: [] };
  const ordered: ReferenceScope = { ...scope, inputs: [...scope.inputs].sort((a, b) => a.slot - b.slot) };
  const contexts = referenceContexts(code, refs, language);
  const places = language === "json" && grammar === VEGA_LITE ? vegaFieldPlaces(code, refs, contexts) : null;
  const problems: ReferenceProblem[] = [];
  let out = "";
  let last = 0;
  refs.forEach((ref, index) => {
    out += code.slice(last, ref.start);
    const written = code.slice(ref.start, ref.end);
    const parsed = parseReference(ref.inner);
    const problem = places !== null && parsed.kind === "input" && asksByKind(parsed.layer ?? "")
      ? kindElsewhereMessage(written)
      : referenceProblem(written, ref.inner, ordered, contexts[index], language);
    if (problem !== null) {
      // A menu's words name no reference, so code that reads it twice says them once.
      if (problem.startsWith(written) || !problems.some((said) => said.message === problem)) {
        problems.push({ reference: written, message: problem });
      }
      out += written;
    } else {
      out += resolvedText(ref.inner, ordered, contexts[index], language, places?.[index], places !== null);
    }
    last = ref.end;
  });
  out += code.slice(last);
  return { code: out, problems };
}

/** One message for a failed run, one line per problem: a chip the text writes
 * several times, as a map of several layers does, is told of once. */
export function describeReferenceProblems(problems: ReferenceProblem[]): string {
  return [...new Set(problems.map((p) => p.message))].join("\n");
}

/** Why a node with several inputs cannot run yet: the circles in *slots* hold
 * nothing. One line per input. */
export function describeEmptyInputs(slots: number[], inputs: InputScope[]): string {
  return slots
    .map((slot) => {
      const label = inputs.find((i) => i.slot === slot)?.label;
      return `${inputName(slot)}${label ? ` (from ${label})` : ""} has no value yet. Run the node that feeds it.`;
    })
    .join("\n");
}

/** Where Python or JavaScript *code* names an input by typing its name,
 * `input_1`: outside strings, comments and references, or inside the braces
 * of a Python f-string or a JavaScript template literal, where it is code. */
export function inputNamesIn(code: string, language: CodeLanguage): { start: number; end: number; slot: number }[] {
  if (isJson(language)) return [];
  const refs = findReferences(code);
  const found: CodeReference[] = [];
  const re = new RegExp(INPUT_NAME_PATTERN, "g");
  let match: RegExpExecArray | null;
  while ((match = re.exec(code)) !== null) {
    const start = match.index;
    const end = start + match[0].length;
    if (refs.some((r) => start < r.end && end > r.start)) continue;
    found.push({ start, end, inner: match[1] });
  }
  const inCode = readsNamesAt(code, found.map((f) => f.start), language);
  return found
    .filter((_, index) => inCode[index])
    .map((f) => ({ start: f.start, end: f.end, slot: Number(f.inner) }));
}

type ScanFrame =
  | { kind: "code" | "comment" | "block" | "spec" }
  | { kind: "string"; quote: string; interpolates: boolean }
  | { kind: "expression"; depth: number };

/** The prefix of the Python string whose quote is at *quoteAt*: `f`, `rf`,
 * `b`, ..., or "" for none. */
function pythonStringPrefix(code: string, quoteAt: number): string {
  let start = quoteAt;
  while (start > 0 && quoteAt - start < 2 && /[A-Za-z]/.test(code[start - 1])) start -= 1;
  if (start > 0 && /[\w$]/.test(code[start - 1])) return "";
  const prefix = code.slice(start, quoteAt);
  return /^(?:[rRbBuUfF]|[fF][rR]|[rR][fF]|[bB][rR]|[rR][bB])$/.test(prefix) ? prefix : "";
}

/**
 * Whether each of *offsets* (ascending) in *code* is where the code reads
 * names: outside strings and comments, or inside the `{...}` of a Python
 * f-string (its format spec's own `{...}` included) or the `${...}` of a
 * JavaScript template literal, at any depth. An f-string's `{{` and `}}`
 * are text.
 */
function readsNamesAt(code: string, offsets: number[], language: CodeLanguage): boolean[] {
  const result: boolean[] = [];
  const stack: ScanFrame[] = [{ kind: "code" }];
  let i = 0;
  while (result.length < offsets.length) {
    const top = stack[stack.length - 1];
    while (result.length < offsets.length && offsets[result.length] <= i) {
      result.push(top.kind === "code" || top.kind === "expression");
    }
    if (i >= code.length) break;
    const ch = code[i];
    if (top.kind === "code" || top.kind === "expression") {
      if (language === "python" && ch === "#") {
        stack.push({ kind: "comment" });
      } else if (language === "javascript" && (code.startsWith("//", i) || code.startsWith("/*", i))) {
        stack.push({ kind: code[i + 1] === "/" ? "comment" : "block" });
        i += 1;
      } else if (ch === '"' || ch === "'" || (language === "javascript" && ch === "`")) {
        const triple = language === "python" && code.startsWith(ch.repeat(3), i);
        const quote = triple ? ch.repeat(3) : ch;
        const interpolates = language === "python" ? /f/i.test(pythonStringPrefix(code, i)) : ch === "`";
        stack.push({ kind: "string", quote, interpolates });
        i += quote.length;
        continue;
      } else if (top.kind === "expression") {
        if (ch === "(" || ch === "[" || ch === "{") {
          top.depth += 1;
        } else if ((ch === ")" || ch === "]") && top.depth > 0) {
          top.depth -= 1;
        } else if (ch === "}") {
          if (top.depth > 0) top.depth -= 1;
          else stack.pop();
        } else if (language === "python" && ch === ":" && top.depth === 0) {
          stack.push({ kind: "spec" });
        }
      }
      i += 1;
      continue;
    }
    if (top.kind === "comment") {
      if (ch === "\n") stack.pop();
    } else if (top.kind === "block") {
      if (code.startsWith("*/", i)) {
        stack.pop();
        i += 1;
      }
    } else if (top.kind === "spec") {
      if (ch === "{") {
        stack.push({ kind: "expression", depth: 0 });
      } else if (ch === "}") {
        // The end of the spec is the end of its replacement field.
        stack.pop();
        stack.pop();
      }
    } else if (top.kind === "string") {
      if (ch === "\\") {
        // A backslash keeps the next character in the string, but not a brace
        // that opens a replacement field.
        i += top.interpolates && (code[i + 1] === "{" || code[i + 1] === "}") ? 1 : 2;
        continue;
      }
      if (top.interpolates && language === "python" && (code.startsWith("{{", i) || code.startsWith("}}", i))) {
        i += 2;
        continue;
      }
      if (top.interpolates && (language === "python" ? ch === "{" : code.startsWith("${", i))) {
        stack.push({ kind: "expression", depth: 0 });
        i += language === "python" ? 1 : 2;
        continue;
      }
      if (code.startsWith(top.quote, i)) {
        stack.pop();
        i += top.quote.length;
        continue;
      }
      // An unterminated one-line string ends with its line.
      if (ch === "\n" && top.quote.length === 1 && top.quote !== "`") stack.pop();
    }
    i += 1;
  }
  while (result.length < offsets.length) result.push(false);
  return result;
}

/**
 * *code* after circle *removedSlot* lost its edge and the circles below it
 * moved up one: references, an input's scenario chip among them, and typed
 * input names (in *language*) to later inputs count one less, and those to the
 * removed input become `[!! input_? !!]` (`[!! scenario input_? !!]`), which
 * reports itself. Other references, and the text around them, are kept as
 * written.
 */
export function renumberInputReferences(code: string, removedSlot: number, language: CodeLanguage = "python"): string {
  const edits: { start: number; end: number; text: string }[] = [];
  const moved = (slot: number) => (slot === removedSlot ? null : slot - 1);
  for (const ref of findReferences(code)) {
    const parsed = parseReference(ref.inner);
    if (parsed.kind === "scenario" && parsed.chip === "input") {
      if (parsed.slot === null || parsed.slot < removedSlot) continue;
      edits.push({ start: ref.start, end: ref.end, text: referenceText(scenarioInputReferenceInner(moved(parsed.slot))) });
      continue;
    }
    if (parsed.kind !== "input" || parsed.slot === null || parsed.slot < removedSlot) continue;
    const slot = moved(parsed.slot);
    edits.push({ start: ref.start, end: ref.end, text: referenceText(inputReferenceInner(slot, parsed.column, parsed.layer)) });
  }
  for (const name of inputNamesIn(code, language)) {
    if (name.slot < removedSlot) continue;
    const text = name.slot === removedSlot ? referenceText(inputName(null)) : inputName(name.slot - 1);
    edits.push({ start: name.start, end: name.end, text });
  }
  edits.sort((a, b) => a.start - b.start);
  let out = "";
  let last = 0;
  for (const edit of edits) {
    out += code.slice(last, edit.start) + edit.text;
    last = edit.end;
  }
  return edits.length === 0 ? code : out + code.slice(last);
}

/**
 * *widgets*, a node's, after circle *removedSlot* lost its edge and the
 * circles below it moved up one, as its code is (`renumberInputReferences`): a
 * dataset widget a later input picks, and a menu it lists, name that input by
 * its new circle, and one of the removed input's reads `input_?`, which says so
 * (`gonePick`, `menuProblem`). Any other widget is kept as it is, and *widgets*
 * itself when no pick changes.
 */
export function renumberPicks(widgets: unknown, removedSlot: number): unknown {
  if (!Array.isArray(widgets)) return widgets;
  const moved = widgets.map((widget) => {
    const by = widget?.options ? pickedBy(widget) ?? choicesFrom(widget) : null;
    if (by === null || by.slot < removedSlot) return widget;
    const pick = inputReferenceInner(by.slot === removedSlot ? null : by.slot - 1, by.key ?? undefined);
    return { ...widget, options: { ...widget.options, [isPicked(widget) ? "pickedBy" : "choicesFrom"]: pick } };
  });
  return moved.some((widget, at) => widget !== widgets[at]) ? moved : widgets;
}

/** The names of the selection tags *code* references, each once, in order.
 * Kept in sync with `selection_names_in` in `code_references.py`. */
export function selectionNamesIn(code: string): string[] {
  const names: string[] = [];
  for (const ref of findReferences(code)) {
    const parsed = parseReference(ref.inner);
    if (parsed.kind === "selection" && !names.includes(parsed.name)) names.push(parsed.name);
  }
  return names;
}
