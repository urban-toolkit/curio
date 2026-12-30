/**
 * The numbers of a Data Pool's tabs, by which the nodes below it call the
 * tables with no name of their own: `input_0`, `input_1` and so on.
 *
 * A pool shows no tab for a table with no rows, and hands none on: a chart or a
 * map draws nothing of it. The table keeps its number all the same, so that a
 * filter which empties one gives no other its number, as in a run on the server
 * (sandbox/util/pool_tabs.py). So beside its tabs the pool names those tables,
 * each with its number among them all (`noRows`), and who reads the tabs by
 * their places counts by it.
 */

/** A tab of a Data Pool whose table has no rows. */
export interface EmptyTab {
  /** Its number among all the pool's tabs, from 0. */
  at: number;
  /** The tab: its table's or its layer's envelope, which holds no row. */
  tab: any;
}

const asList = (noRows: unknown): EmptyTab[] => (Array.isArray(noRows) ? noRows : []);

/** The number of each of *count* tabs, in order, beside those with no rows. */
export function tabNumbers(count: number, noRows: unknown): number[] {
  const empty = new Set(asList(noRows).map(({ at }) => at));
  const numbers: number[] = [];
  for (let number = 0; numbers.length < count; number += 1) if (!empty.has(number)) numbers.push(number);
  return numbers;
}

/** *tabs* with those with no rows among them, each in the place its number says. */
export function everyTab(tabs: readonly any[], noRows: unknown): any[] {
  const all = [...tabs];
  for (const { at, tab } of [...asList(noRows)].sort((one, other) => one.at - other.at)) all.splice(at, 0, tab);
  return all;
}

/** *input*, what a node is handed, with every tab of the Data Pool it came from in its place, those with no rows too; itself when the pool names none. */
export function withEveryTab(input: any): any {
  if (asList(input?.noRows).length === 0) return input;
  const { noRows, ...handed } = input;
  const several = handed.dataType === "outputs" && Array.isArray(handed.data);
  return { ...(several ? handed : {}), dataType: "outputs", data: everyTab(several ? handed.data : [handed], noRows) };
}
