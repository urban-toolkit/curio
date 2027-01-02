/**
 * What an editor says of a wrong word in a document of a package's grammar
 * (the manifest's `grammars`): a choice that is none of those its rules give,
 * or a name that they give no place for, each with what was meant.
 *
 * The rules are a JSON Schema. Monaco finds where a document does not fit them
 * and underlines it (documentRules), and the run checks the document again in
 * the sandbox (`sandbox/util/documents.py`). Both say these words, so a node
 * that runs with the mistake stops with what its editor said:
 * `documentWords.cases.json` holds the cases both sides run. Pure.
 */
import { placeAt, type DocumentStep } from "./documentCall";

/** A grammar's rules, or a part of them. */
export type Rules = Record<string, unknown>;

/** The most choices a mistake names, and the longest value it quotes. */
const MOST_CHOICES = 24;
const MOST_QUOTED = 60;

const isRules = (value: unknown): value is Rules => typeof value === "object" && value !== null && !Array.isArray(value);

/** *value* as a mistake quotes it: a text in single quotes, any other value as
 * JSON writes it, cut when it is long. */
function quoted(value: unknown): string {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  const cut = text.length <= MOST_QUOTED ? text : `${text.slice(0, MOST_QUOTED)}...`;
  return typeof value === "string" ? `'${cut}'` : cut;
}

/** *values* in a row, a text without quotes, the first MOST_CHOICES of them. */
function listed(values: readonly unknown[]): string {
  const words = values.map((value) => (typeof value === "string" ? value : JSON.stringify(value)));
  const more = words.length - MOST_CHOICES;
  return words.slice(0, MOST_CHOICES).join(", ") + (more > 0 ? ` and ${more} more` : "");
}

/** How many letters added, left out or changed make *one* into *other*. */
function distance(one: string, other: string): number {
  const row = Array.from({ length: other.length + 1 }, (_, at) => at);
  for (let i = 1; i <= one.length; i += 1) {
    let before = row[0];
    row[0] = i;
    for (let j = 1; j <= other.length; j += 1) {
      const above = row[j];
      row[j] = Math.min(above + 1, row[j - 1] + 1, before + (one[i - 1] === other[j - 1] ? 0 : 1));
      before = above;
    }
  }
  return row[other.length];
}

/** " Did you mean <one of *words*>?" for the one nearest to *word*, when it is
 * near: the same but for its case or a third of its letters, or the only one
 * that starts with it. Else nothing. */
function near(word: unknown, words: readonly unknown[]): string {
  if (typeof word !== "string" || word === "" || word.length > MOST_QUOTED) return "";
  const low = word.toLowerCase();
  const texts = words.filter((other): other is string => typeof other === "string");
  let found: string | undefined;
  let least = Infinity;
  for (const other of texts) {
    const away = distance(low, other.toLowerCase());
    if (away < least) [found, least] = [other, away];
  }
  if (least > Math.floor(word.length / 3)) {
    const starting = texts.filter((other) => other.toLowerCase().startsWith(low));
    found = starting.length === 1 ? starting[0] : undefined;
  }
  return found === undefined ? "" : ` Did you mean ${found}?`;
}

/** What is said of *value* where the rules take one of *choices*. */
export function wrongChoice(value: unknown, choices: readonly unknown[]): string {
  return `${quoted(value)} is not one of its choices.${near(value, choices)} It takes ${listed(choices)}`;
}

/** What is said of *name*, a name of an object that the rules give *names*. */
export function wrongName(name: string, names: readonly string[]): string {
  const sorted = [...names].sort();
  return `there is no ${quoted(name)} here.${near(name, sorted)}${sorted.length > 0 ? ` It takes ${listed(sorted)}` : ""}`;
}

/** The values *rules* take when they take some values alone: those of an
 * `enum`, a `const`, or an `anyOf` or `oneOf` of such rules. */
function choicesOf(rules: unknown): unknown[] | null {
  if (!isRules(rules)) return null;
  if (Array.isArray(rules.enum)) return rules.enum;
  if ("const" in rules) return [rules.const];
  for (const shapes of [rules.anyOf, rules.oneOf]) {
    const each = Array.isArray(shapes) ? shapes.map(choicesOf) : [];
    if (each.length > 0 && !each.includes(null)) return each.flatMap((values) => values ?? []);
  }
  return null;
}

/** What `#/a/b` names in *root*, or undefined. */
function partOf(root: Rules, ref: unknown): unknown {
  if (typeof ref !== "string" || !ref.startsWith("#")) return undefined;
  let found: unknown = root;
  for (const step of ref.split("/").slice(1)) {
    const name = decodeURIComponent(step).replace(/~1/g, "/").replace(/~0/g, "~");
    found = Array.isArray(found) ? found[Number(name)] : isRules(found) ? found[name] : undefined;
  }
  return found;
}

/** Each of the rules in *parts*, parts of *root*, that a value has to fit, once:
 * their own, those they refer to, and those of their shapes. */
function shapesOf(root: Rules, parts: readonly unknown[]): Rules[] {
  const found = new Set<Rules>();
  const left = [...parts].reverse();
  while (left.length > 0) {
    const rules = left.pop();
    if (!isRules(rules) || found.has(rules)) continue;
    found.add(rules);
    const inner = [rules.allOf, rules.anyOf, rules.oneOf].flatMap((shapes) => (Array.isArray(shapes) ? shapes : []));
    const more = [...inner, rules.then, rules.else, ...("$ref" in rules ? [partOf(root, rules.$ref)] : [])];
    left.push(...more.reverse());
  }
  return [...found];
}

/** The rules of the value *path* leads to in a document of *root*. */
function rulesAt(root: Rules, path: readonly DocumentStep[]): Rules[] {
  let here = shapesOf(root, [root]);
  for (const step of path) {
    here = shapesOf(root, here.map((rules) => {
      if (typeof step === "number") {
        const first = Array.isArray(rules.prefixItems) ? rules.prefixItems[step] : undefined;
        return first ?? rules.items;
      }
      const named = isRules(rules.properties) && Object.prototype.hasOwnProperty.call(rules.properties, step);
      return named ? (rules.properties as Rules)[step] : rules.additionalProperties;
    }));
  }
  return here;
}

/**
 * What to say where the editor found that *text*, a document of the grammar
 * whose rules are *rules*, does not fit them at *offset*, in place of Monaco's
 * words: of a value that is none of its choices, or a name that has no place
 * there. Null for any other mistake, which keeps Monaco's words: where the text
 * before it is no JSON, and a name in an object of several shapes, since the
 * run names those of the shape the whole object is nearest to.
 */
export function wordsAt(rules: Rules, text: string, offset: number): string | null {
  const place = placeAt(text, offset);
  if (place === null) return null;
  if (place.kind === "name") {
    const closed = rulesAt(rules, place.path)
      .filter((part) => part.additionalProperties === false)
      .map((part) => Object.keys(isRules(part.properties) ? part.properties : {}))
      .filter((names) => !names.includes(place.said));
    return closed.length === 1 ? wrongName(place.said, closed[0]) : null;
  }
  const choices = rulesAt(rules, place.path).map(choicesOf).find((values) => values !== null && !values.includes(place.said));
  return choices ? wrongChoice(place.said, choices) : null;
}
