/**
 * A document that runs, as the code of its node: one call of a function of its
 * package.
 *
 * A package brings a grammar with the function that takes a document of it
 * (the manifest's `grammars`). As the node runs, the document is that
 * function's argument:
 *
 *     from garden_plan import plan
 *
 *     return plan(checked({"season": "spring", "beds": input_0}))
 *
 * So the node runs, is stored, goes out of date and is copied as a node with
 * code is. `checked` is the sandbox's check by the grammar's rules.
 *
 * `asCall` writes the call with the document's chips still in it, which
 * `resolveReferences` then writes as in any Python code. A chip that is a whole
 * value is that value, in quotes or not: `"[!! input_1 !!]"` is what input 1
 * holds, and not its name. A document is read here only to be written as
 * Python and to say where it is no JSON.
 *
 * The browser's twin of `execution/document_call.py`, which a run on the server
 * goes through. A stored result is found by its node's code, so both write the
 * same text, to the letter: `documentCall.cases.json` holds the cases both
 * sides run. Pure.
 */
import {
  findReferences,
  parseReference,
  resolveReferences,
  type CodeLanguage,
  type CodeReference,
  type ReferenceProblem,
  type ReferenceScope,
} from "./codeReferences";

/** How deep a document may nest: Python's own parser stops at 200. */
const MAX_DEPTH = 100;

const NUMBER = /-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?(?![0-9A-Za-z_.])/y;
const WORD = /(true|false|null)(?![0-9A-Za-z_])/y;
const PYTHON_WORDS: Record<string, string> = { true: "True", false: "False", null: "None" };
/** What stands between a string's quotes and its chips. */
// eslint-disable-next-line no-control-regex
const TEXT = /(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*/y;
const CLOSES: Record<string, string> = { "{": "}", "[": "]" };

/** Where the document is no JSON, and what is wrong there. */
class Mistake extends Error {
  constructor(
    readonly at: number,
    readonly words: string,
  ) {
    super(words);
  }
}

/** *pattern* at *at* of *text*, which it may not read past *end*. */
function matchAt(pattern: RegExp, text: string, at: number, end = text.length): string | null {
  pattern.lastIndex = at;
  return pattern.exec(end === text.length ? text : text.slice(0, end))?.[0] ?? null;
}

/**
 * The call of *run*, `<module>:<name>`, with *document* as its argument, its
 * chips as they are written; or the document as it is, and the line and the
 * column where it is no JSON. An empty document is `{}`. *checked* false leaves
 * the sandbox's check out, for whoever runs the call elsewhere.
 */
export function asCall(document: string, run: string, checked = true): { code: string; mistake: string | null } {
  const text = /[^ \t\n\r]/.test(document) ? document : "{}";
  let argument: string;
  try {
    argument = asPython(text);
  } catch (mistake) {
    if (!(mistake instanceof Mistake)) throw mistake;
    const before = text.slice(0, mistake.at).split("\n");
    const column = before[before.length - 1].length + 1;
    return { code: document, mistake: `Line ${before.length}, column ${column} of the document: ${mistake.words}.` };
  }
  const colon = run.indexOf(":");
  const name = run.slice(colon + 1);
  const given = checked ? `checked(${argument})` : argument;
  return { code: `from ${run.slice(0, colon)} import ${name}\n\nreturn ${name}(${given})`, mistake: null };
}

/** A step into a document: a name in an object, or a place in a list, from 0. */
export type DocumentStep = string | number;

/** What starts at a place of a document: a name of an object, whose *path* is
 * the object's, or a value, each with what it says, a value's as JSON reads it. */
export interface DocumentPlace {
  kind: "name" | "value";
  path: DocumentStep[];
  said: unknown;
}

/** What starts at *offset* in *document*, or null: nothing does, it is a list
 * or an object, or the text before it is no JSON. */
export function placeAt(document: string, offset: number): (DocumentPlace & { kind: "name"; said: string }) | (DocumentPlace & { kind: "value" }) | null {
  let found: DocumentPlace | null = null;
  try {
    asPython(document, (at, place) => {
      if (at === offset) found = place();
    });
  } catch (mistake) {
    if (!(mistake instanceof Mistake)) throw mistake;
  }
  return found;
}

type Chips = Map<number, CodeReference & { text: string }>;

/** *text*, JSON with chips, as a Python literal laid out as it is. *tell* is
 * told of each name, and of each value that holds no other, where it starts. */
function asPython(text: string, tell: (at: number, place: () => DocumentPlace) => void = () => undefined): string {
  const chips: Chips = new Map(findReferences(text).map((ref) => [ref.start, { ...ref, text: text.slice(ref.start, ref.end) }]));
  const starts = [...chips.keys()];
  const out: string[] = [];
  /** The brackets open, each with the names its object holds so far, and the
   * name or the place in its list of the value read now. */
  const opened: { bracket: string; names: Set<string>; step: DocumentStep }[] = [];
  const path = () => opened.map(({ step }) => step);
  let wants = "value";
  let at = 0;
  const afterAValue = () => (opened.length > 0 ? "comma" : "end");
  const closing = () => CLOSES[opened[opened.length - 1].bracket];

  for (;;) {
    const start = at;
    while (at < text.length && " \t\n\r".includes(text[at])) at += 1;
    out.push(text.slice(start, at));
    if (at === text.length) {
      if (opened.length > 0) throw new Mistake(at, `it ends here, and a ${closing()} is missing`);
      return out.join("");
    }
    const char = text[at];
    if (wants === "first name" || wants === "name") {
      if (char === '"') {
        const { said, written, end } = stringAt(text, at, chips, starts, true);
        const { names } = opened[opened.length - 1];
        if (names.has(said)) throw new Mistake(at, `${JSON.stringify(said)} is there twice`);
        names.add(said);
        tell(at, () => ({ kind: "name", path: path().slice(0, -1), said }));
        opened[opened.length - 1].step = said;
        out.push(written);
        wants = "colon";
        at = end;
        continue;
      }
      if (char !== "}") throw new Mistake(at, "a name in double quotes is missing before this");
      if (wants === "name") throw new Mistake(at, "there is a comma too many before this");
    } else if (wants === "colon") {
      if (char !== ":") throw new Mistake(at, "a colon is missing before this");
      out.push(char);
      wants = "value";
      at += 1;
      continue;
    } else if (wants === "end") {
      throw new Mistake(at, "nothing can follow the document");
    } else if (wants === "comma") {
      if (char === ",") {
        out.push(char);
        const holder = opened[opened.length - 1];
        wants = holder.bracket === "{" ? "name" : "item";
        if (typeof holder.step === "number") holder.step += 1;
        at += 1;
        continue;
      }
      if (!"}]".includes(char)) throw new Mistake(at, "a comma is missing before this");
    } else if (chips.has(at)) {
      const chip = chips.get(at)!;
      out.push(chip.text);
      wants = afterAValue();
      at = chip.end;
      continue;
    } else if (char === '"') {
      const { said, written, end } = stringAt(text, at, chips, starts, false);
      tell(at, () => ({ kind: "value", path: path(), said }));
      out.push(written);
      wants = afterAValue();
      at = end;
      continue;
    } else if ("{[".includes(char)) {
      if (opened.length === MAX_DEPTH) throw new Mistake(at, `it is nested more than ${MAX_DEPTH} deep`);
      opened.push({ bracket: char, names: new Set(), step: char === "{" ? "" : 0 });
      out.push(char);
      wants = char === "{" ? "first name" : "first item";
      at += 1;
      continue;
    } else if (!(char === "]" && (wants === "first item" || wants === "item"))) {
      const found = matchAt(WORD, text, at) ?? matchAt(NUMBER, text, at);
      if (found === null) {
        throw new Mistake(
          at,
          ",:]}".includes(char) ? "a value is missing before this" : "this is no value: a text stands in double quotes",
        );
      }
      tell(at, () => ({ kind: "value", path: path(), said: JSON.parse(found) }));
      out.push(PYTHON_WORDS[found] ?? found);
      wants = afterAValue();
      at += found.length;
      continue;
    } else if (wants === "item") {
      throw new Mistake(at, "there is a comma too many before this");
    }
    // A bracket that closes.
    if (closing() !== char) throw new Mistake(at, `a ${closing()} is missing before this`);
    opened.pop();
    out.push(char);
    wants = afterAValue();
    at += 1;
  }
}

/** The first of *starts*, in order, that is no less than *from*, or *none*. */
function firstFrom(starts: number[], from: number, none: number): number {
  let low = 0;
  let high = starts.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (starts[middle] < from) low = middle + 1;
    else high = middle;
  }
  return low < starts.length ? starts[low] : none;
}

/** The string that starts at *at*: its text, what Python writes for it, and
 * where it ends. One that is a single chip of an input or of a layer, and no
 * *name*, is that chip alone. */
function stringAt(
  text: string,
  at: number,
  chips: Chips,
  starts: number[],
  name: boolean,
): { said: string; written: string; end: number } {
  const said: string[] = [];
  const written: string[] = [];
  const inside: CodeReference[] = [];
  let start = at + 1;
  for (;;) {
    const next = firstFrom(starts, start, text.length);
    const found = matchAt(TEXT, text, start, next) ?? "";
    const piece = JSON.parse(`"${found}"`) as string;
    said.push(piece);
    written.push(inAPythonString(piece));
    start += found.length;
    if (start !== next || next === text.length) break;
    const chip = chips.get(next)!;
    said.push(chip.text);
    written.push(chip.text);
    inside.push(chip);
    start = chip.end;
  }
  if (start === text.length || "\r\n".includes(text[start])) throw new Mistake(at, "this text has no closing quote");
  if (text[start] !== '"') {
    throw new Mistake(start, "a text cannot hold this: write \\\\ for a backslash and \\n for a new line");
  }
  const whole = said.join("");
  if (!name && inside.length === 1 && whole === text.slice(inside[0].start, inside[0].end)) {
    const parsed = parseReference(inside[0].inner);
    if (parsed.kind === "input" && parsed.column === undefined) return { said: whole, written: whole, end: start + 1 };
  }
  return { said: whole, written: `"${written.join("")}"`, end: start + 1 };
}

/** *text* between the double quotes of a Python string: as JSON writes it, and
 * a chip's brackets that were written as an escape kept from being one. */
function inAPythonString(text: string): string {
  return JSON.stringify(text).slice(1, -1).split("[!!").join("\\x5b!!");
}

/**
 * The code a run of a node sends for what it holds, *content*: its references
 * resolved (`resolveReferences`), and, for a document that *run*, a function of
 * its package, takes, the call of it (`asCall`), whose chips are written as in
 * Python code. A document that is no JSON has one problem, which says where.
 */
export function nodeCode(
  content: string,
  scope: ReferenceScope,
  language: CodeLanguage,
  { grammar, run, checked = true }: { grammar?: string; run?: string; checked?: boolean } = {},
): { code: string; problems: ReferenceProblem[] } {
  if (!run) return resolveReferences(content, scope, language, grammar);
  const { code, mistake } = asCall(content, run, checked);
  if (mistake !== null) return { code, problems: [{ reference: "", message: mistake }] };
  return resolveReferences(code, scope, "python");
}
