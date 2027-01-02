/**
 * Whether a typed search finds a row: the rule of every search the page
 * answers by itself, those of the Node, Model, Agent and Skill Catalogs, of a
 * dataflow's own scenarios, of the gallery and of a dataset's fields.
 *
 * It is the server's rule (`matches`, backend/app/common/text_match.py, which
 * says it in full): every word of the search is in the row's texts, in any
 * order, as a whole word or inside a longer one, with case and accents left
 * out, and a plural finds its singular. Both sides run `textMatch.cases.json`.
 */
import { scenarioNameKey } from './scenarioNames';

/** How a word ends when its plural adds `es` rather than `s`. */
const ES_PLURAL = /(?:[rszx]|ch|sh)es$/;

/** *text* without case or accents, its words one space apart. */
function fold(text: string): string {
  // scenarioNameKey folds the case and reads white space as Python does.
  return scenarioNameKey(text.normalize('NFKD').replace(/\p{M}/gu, ''));
}

/** *word*, and the singulars it could be the plural of. */
function forms(word: string): string[] {
  if (word.length < 4 || !word.endsWith('s')) return [word];
  const found = [word, word.slice(0, -1)];
  if (word.length >= 5 && ES_PLURAL.test(word)) found.push(word.slice(0, -2));
  else if (word.length >= 5 && word.endsWith('ies')) found.push(`${word.slice(0, -3)}y`);
  return found;
}

/** Whether every word of *query* is in one of *texts*. No words find every row. */
export function matchesWords(query: string, ...texts: (string | null | undefined)[]): boolean {
  const words = fold(query).split(' ');
  const text = fold(texts.filter(Boolean).join(' '));
  return words.every((word) => forms(word).some((form) => text.includes(form)));
}
