/**
 * The names a document calls its tables by follow them when a connection goes
 * (utils/references/followedNames.ts), where a table came called by the number
 * of another circle: a node above that changed its `input_0` in place hands it
 * on under that name, and `input_1` is the table of circle 1 all the same.
 *
 * How names follow through Data Pools, views and Map Editors is in
 * adapters/node/dataPoolByTabs.test.tsx, and on the canvas in
 * providers/growingInputCircles.test.tsx.
 */
import { followNames, type NamingKind, type NamingNode, type Tables } from "../../utils/references/followedNames";

const GONE = "[!! input_? !!]";

const map = (...names: string[]) => JSON.stringify({ map: { layerRefs: names.map((dataRef) => ({ dataRef })) } });

/**
 * The text *code* of a node of *kind* once the source on circle *goes* went
 * and the circles after it moved up. Each of *brings* is what the source on
 * that circle hands on: its tables by their names. With *above*, the circles
 * are those of a view that feeds the node alone.
 */
function followed(kind: NamingKind, code: string, brings: Tables[], goes: number, above?: NamingKind): string {
  const into = above ? "above" : "reader";
  const nodes: NamingNode[] = [
    ...brings.map((_tables, at) => ({ id: `source-${at}` })),
    ...(above ? [{ id: "above", kind: above, code: above === "autark" ? map("pieces") : "" }] : []),
    { id: "reader", kind, code },
  ];
  const wired = brings.map((_tables, slot) => ({ id: `circle-${slot}`, source: `source-${slot}`, target: into, slot }));
  const last = above ? [{ id: "alone", source: "above", target: "reader", slot: 0 }] : [];
  const left = wired.filter(({ slot }) => slot !== goes).map((edge, slot) => ({ ...edge, slot }));
  const tablesOf = ({ id }: { id: string }) => brings[Number(id.slice("circle-".length))];
  return followNames({ nodes, edges: [...wired, ...last] }, { nodes, edges: [...left, ...last] }, tablesOf).get("reader")?.code ?? code;
}

describe("a map of several circles, with a table called by another circle's number", () => {
  test.each<[string, string[][], number, Record<string, string>]>([
    ["the circle before it goes: its table is input_0 then, and the text that meant the first says it is gone",
      [["pieces"], ["input_0"]], 0, { pieces: "pieces", input_0: GONE, input_1: "input_0", input_1_input_0: "input_0" }],
    ["its own circle goes, the last: each text waits for the next connection there",
      [["pieces"], ["input_0"]], 1, { input_0: "input_0", input_1: "input_1", input_1_input_0: "input_1_input_0" }],
    ["the circle whose number it is called by goes, the last: no text that meant that circle reads it",
      [["roads"], ["input_2", "parks"], ["lamps"]], 2, { input_0: "input_0", input_2: GONE, input_1_input_2: "input_2" }],
    ["of two called alike, each text keeps its own",
      [["pieces"], ["input_0"], ["input_0"]], 0, { input_0: GONE, input_1: "input_0", input_1_input_0: "input_0", input_2: "input_1", input_2_input_0: "input_1" }],
    ["one of several on its circle goes by both numbers, then by the name it came with, as the one beside it does",
      [["pieces"], ["input_0", "input_1", "corners"]], 0, { input_0: GONE, input_1_input_0: "input_0", input_1: "input_1", corners: "corners" }],
    ["one read by the name it came with, which no other table had, is still",
      [["roads", "parks"], ["input_0"]], 0, { roads: "roads", input_0: "input_0", input_1: "input_0" }],
  ])("%s", (_name, brings, goes, names) => {
    const { map: { layerRefs } } = JSON.parse(followed("autark", map(...Object.keys(names)), brings, goes));
    expect(Object.fromEntries(Object.keys(names).map((name, at) => [name, layerRefs[at].dataRef]))).toEqual(names);
  });

  test("a SQL query names it by both numbers too", () => {
    const query = (...names: string[]) => JSON.stringify({ data: [{ type: "sql", outputTableName: "busy", query: `SELECT ${names[1]}.id FROM ${names.join(", ")}` }] });
    expect(followed("autark", query("input_0", "input_1_input_0"), [["pieces"], ["input_0", "corners"]], 0)).toBe(query(GONE, "input_0"));
  });
});

test("a chart reads each input by its circle, whatever the table there is called", () => {
  const chart = (name: string) => JSON.stringify({ data: { name }, mark: "bar" });
  expect(followed("chart", chart("input_1"), [["pieces"], ["input_0"]], 0)).toBe(chart("input_0"));
  expect(followed("chart", chart("input_0"), [["pieces"], ["input_0"]], 0)).toBe(chart(GONE));
});

test("a view hands such a table on under the name it came with, and so does a map that only draws it", () => {
  for (const above of ["view", "autark"] as const) {
    // On the one circle below, `input_0` is that table's own name and `input_1` its place there.
    expect([above, followed("autark", map("input_0", "input_1"), [["pieces"], ["input_0"]], 0, above)]).toEqual([above, map("input_0", "input_0")]);
  }
});
