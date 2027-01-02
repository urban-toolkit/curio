/**
 * Whether a typed search finds a row: the rule of every search the page
 * answers by itself, those of the Node, Model, Agent and Skill Catalogs, of a
 * dataflow's own scenarios, of the gallery and of a dataset's fields.
 *
 * It is the server's rule (`matches`, backend/app/common/text_match.py, which
 * says it in full): every word of the search is in the row's texts, in any
 * order, as a whole word or inside a longer one, with case, accents and the
 * punctuation at the ends of a typed word left out, and a plural finds its
 * singular from the start of a word. Both sides run `textMatch.cases.json`.
 */
import { scenarioNameKey } from './scenarioNames';

/** How a word ends when its plural adds `es` rather than `s`. */
const ES_PLURAL = /(?:[rszx]|ch|sh)es$/;

/** *text* without case or accents, its words one space apart. */
function fold(text: string): string {
  // scenarioNameKey folds the case and reads white space as Python does.
  return scenarioNameKey(text.normalize('NFKD').replace(/\p{M}/gu, ''));
}

/** The singulars *word* could be the plural of, or its plural in `-ies`. */
function madeForms(word: string): string[] {
  if (word.length >= 3 && word.endsWith('y')) return [`${word.slice(0, -1)}ies`];
  if (word.length < 4 || !word.endsWith('s')) return [];
  const made = [word.slice(0, -1)];
  if (word.length >= 5 && ES_PLURAL.test(word)) made.push(word.slice(0, -2));
  else if (word.length >= 5 && word.endsWith('ies')) made.push(`${word.slice(0, -3)}y`);
  return made;
}

/** Whether *form* begins a word of *text*: no letter or digit comes before it. */
function beginsWord(text: string, form: string): boolean {
  for (let at = text.indexOf(form); at !== -1; at = text.indexOf(form, at + 1)) {
    if (!/[\p{L}\p{N}]$/u.test(text.slice(Math.max(0, at - 2), at))) return true;
  }
  return false;
}

/** Whether every word of *query* is in one of *texts*. No words find every row. */
export function matchesWords(query: string, ...texts: (string | null | undefined)[]): boolean {
  const words = fold(query).split(' ').map((word) => word.replace(/^\p{P}+|\p{P}+$/gu, ''));
  const text = fold(texts.filter(Boolean).join(' '));
  return words.every((word) => text.includes(word) || madeForms(word).some((form) => beginsWord(text, form)));
}
