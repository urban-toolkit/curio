/**
 * How a scenario's name is read (`scenarioNames.json`): every run of white
 * space one space and none at either end, and the case folded, so two names
 * whose keys are equal read alike and name one scenario. The canvas's check
 * of a set's names reads them so (`scenarioNameProblem`,
 * utils/scenarios/scenarioEdits.ts).
 *
 * The agents read them so too (`labels.scenario_key`, the backend's twin):
 * white space is what Python's `str.split()` splits on, which a JavaScript
 * pattern's `\s` is not, and the case is folded as `str.casefold()` folds it,
 * which is `toLowerCase()` then the folds it leaves out. `scenarioNames.json`
 * writes both out, and both sides run `scenarioNames.cases.json`.
 */
import rule from './scenarioNames.json';

const SPACES: ReadonlySet<string> = new Set(Array.from(rule.spaces));
const FOLDS: Readonly<Record<string, string>> = rule.folds;

/** The scenario named *name* as a reader reads its name: "" for none. */
export function scenarioNameKey(name: string): string {
  const words: string[] = [];
  let word = '';
  for (const char of name) {
    if (!SPACES.has(char)) {
      word += char;
    } else if (word) {
      words.push(word);
      word = '';
    }
  }
  if (word) words.push(word);
  return Array.from(words.join(' ').toLowerCase(), (char) => FOLDS[char] ?? char).join('');
}
