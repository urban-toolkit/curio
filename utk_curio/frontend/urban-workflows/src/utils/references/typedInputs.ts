/**
 * The inputs a chart's or a map's document names by typing them (#662):
 * `"data": {"name": "input_1"}` in a Vega-Lite spec, `"dataRef": "input_1"` in
 * an Autark document. Each is the name the node reads that input by, after its
 * place among the wired ones (`inputTableName`); a chip names its input by its
 * circle and is renamed with the code's (`renumberInputReferences`).
 *
 * A typed name is one only where the grammar reads a table or a dataset by
 * its name: a column, a title or a row that reads like one is left alone. The
 * document is read as it is written, with no parse, so one that holds a chip
 * outside a string, or that somebody is typing, is read too, and all that is
 * not renamed keeps its spacing.
 */
import { inputTableName } from "../../contracts/autkGrammar";
import { VEGA_LITE, inputName, referenceText } from "./codeReferences";

/** An object of a document: the key that holds it, or its list, the object
 * that key is in, and its own keys. */
interface HeldObject {
  key: string;
  within: HeldObject | null;
  keys: Set<string>;
}

/** A text of a document that is a value: where it starts, inside its quotes,
 * the key that holds it, or its list, and the object that key is in. */
interface HeldText {
  text: string;
  start: number;
  key: string;
  holder: HeldObject;
}

/** What a document is read by: a chip standing on its own, a text, or a mark
 * that opens or closes an object or a list. */
const TOKEN_RE = /\[!!.*?!!\]|"(?:\\[^]|[^"\\])*"|[{}[\]]/g;

/** The texts of *document* that are values, in order. */
function textsOf(document: string): HeldText[] {
  const texts: HeldText[] = [];
  const open: { object: HeldObject; key: string }[] = [
    { object: { key: "", within: null, keys: new Set() }, key: "" },
  ];
  const colon = /\s*:/y;
  for (const { 0: token, index } of document.matchAll(TOKEN_RE)) {
    const top = open[open.length - 1];
    if (token === "{") {
      open.push({ object: { key: top.key, within: top.object, keys: new Set() }, key: "" });
    } else if (token === "[") {
      open.push({ ...top });
    } else if (token === "}" || token === "]") {
      if (open.length > 1) open.pop();
    } else if (token.startsWith('"')) {
      const text = token.slice(1, -1);
      colon.lastIndex = index + token.length;
      if (colon.test(document)) {
        top.key = text;
        top.object.keys.add(text);
      } else {
        texts.push({ text, start: index + 1, key: top.key, holder: top.object });
      }
    }
  }
  return texts;
}

/** The keys of a Vega-Lite spec that hold rows or the author's own notes. */
const ROWS = new Set(["data", "datasets", "usermeta"]);

/** Whether *text* is the dataset a view or a lookup of a Vega-Lite spec reads:
 * the name of a `data` with no rows of its own (`namesDataset` in
 * utils/vegaDatasets). */
function namesADataset({ key, holder }: HeldText): boolean {
  if (key !== "name" || holder.key !== "data" || holder.keys.has("values") || holder.keys.has("url")) return false;
  for (let above = holder.within; above !== null; above = above.within) if (ROWS.has(above.key)) return false;
  return true;
}

/** The keys an Autark document names a table at, a SQL query's among them. */
const TABLES = new Set(["dataRef", "joinDataRef", "mapRef", "afterRef", "outputTableName", "urlTemplate", "query"]);
/** The keys it names a layer or a view at, each with the key of the name that
 * goes before its table's: a layer's `title`, a view's `id`. */
const KNOWN_BY = new Map([["layer", "title"], ["source", "id"], ["target", "id"]]);

/** The *texts* of an Autark document that stand where it names a table of its
 * node's input: none a table it makes under that name, nor a layer or a view
 * it gives that name itself. */
function namingATable(texts: HeldText[]): HeldText[] {
  const changesIt = (made: HeldText) => texts.some(({ text, key, holder }) => key === "dataRef" && text === made.text
    && (holder === made.holder || (holder.key === "viewpoints" && holder.within === made.holder)));
  const gives = (at: string | undefined, name: string) =>
    texts.some((one) => one.key === at && one.text === name && !(at === "outputTableName" && changesIt(one)));
  return texts.filter(({ text, key }) => (TABLES.has(key) || (KNOWN_BY.has(key) && !gives(KNOWN_BY.get(key), text)))
    && !gives("outputTableName", text));
}

/** A typed input, `input_1`, or `input_1_1`, the next table with no name that input brings. */
const TYPED_RE = /^input_(0|[1-9]\d*)(_[1-9]\d*)?$/;
/** The same anywhere in a SQL query, as a name of its own; or a chip there, whose name is not a typed one. */
const QUERIED_RE = /\[!!.*?!!\]|(?<![\w.$])input_(0|[1-9]\d*)(_[1-9]\d*)?(?![\w$])/g;

/** The grammar of an Autark document, as its template names it (`grammarId`). */
export const AUTK_GRAMMAR = "autk-grammar";

/**
 * *document*, a Vega-Lite spec or an Autark document as *grammar* says, after
 * the input at *removedPlace* among the node's wired ones lost its edge and
 * the ones after it each moved up a place: the inputs it types count one less,
 * and the removed one becomes its chip, `[!! input_? !!]`, which reports
 * itself. A chip, in a SQL query too, is left as it is: it was renamed before.
 */
export function renumberTypedInputs(
  document: string,
  removedPlace: number,
  grammar: typeof VEGA_LITE | typeof AUTK_GRAMMAR,
): string {
  const texts = textsOf(document);
  let out = "";
  let last = 0;
  for (const { text, start, key } of grammar === VEGA_LITE ? texts.filter(namesADataset) : namingATable(texts)) {
    const renamed = text.replace(key === "query" ? QUERIED_RE : TYPED_RE, (name: string, digits?: string, more = "") => {
      if (digits === undefined) return name;
      const place = Number(digits);
      if (place < removedPlace) return name;
      return place === removedPlace ? referenceText(inputName(null)) : inputTableName(place - 1) + more;
    });
    if (renamed === text) continue;
    out += document.slice(last, start) + renamed;
    last = start + text.length;
  }
  return out + document.slice(last);
}
