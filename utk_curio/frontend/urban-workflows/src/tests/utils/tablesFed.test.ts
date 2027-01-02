/**
 * What a document can call the tables an Autark node is fed
 * (utils/tablesFed.ts), which the server asks the page's code in Node, is what
 * the page finds: a map that names a table by one of those names draws it, and
 * a map that names anything else finds no table.
 *
 * tablesFed.cases.json holds the cases. Here the page's own parts read them: a
 * Data Pool on the canvas (hook/useTableData), and the map's read of its input
 * (utils/autkInput). Its other half,
 * `test_agents/test_solve_names_the_tables_there.py`, asks the same of the
 * server.
 */
import { act, renderHook } from "@testing-library/react";
import type { INodeData } from "../../types";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({ workflowNameRef: { current: "wf" } }),
}));
jest.mock("../../providers/ProvenanceProvider", () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
const mockFetchData = jest.fn();
jest.mock("../../services/api", () => ({ fetchData: (...asked: unknown[]) => mockFetchData(...asked) }));

import useTableData from "../../hook/useTableData";
import { autkSourcesFrom, readAutkCircles } from "../../utils/autkInput";
import { normalizeFlowInput } from "../../utils/flowOutputRef";
import { nodeInputFromSlots } from "../../utils/inputSlots";
import { tablesFed, type Feed } from "../../utils/tablesFed";
import held from "../../utils/tablesFed.cases.json";

type Case = { name: string; feeds: Feed[]; tables: string[][]; kinds: string[] };
const CASES = (held.cases as unknown as Case[]).map((c) => [c.name, c] as const);
const OUTPUTS: Record<string, unknown> = { ...held.outputs };

beforeEach(() => {
  mockFetchData.mockReset();
  mockFetchData.mockImplementation(async (artifact: string) => JSON.parse(JSON.stringify(OUTPUTS[artifact])));
});

/** What a pool on the canvas hands on of *input*. */
async function pooled(input: unknown): Promise<unknown> {
  const outputCallback = jest.fn();
  const data = { nodeId: "pool", input, outputCallback } as unknown as INodeData;
  const { result } = renderHook(() => useTableData({ data }));
  await act(async () => { await result.current.processDataAsync(); });
  return outputCallback.mock.calls[0][1];
}

const inputOf = (circles: unknown[]) => nodeInputFromSlots(circles, circles.map((_one, circle) => circle));

/** What *feed* puts on a circle, as the canvas holds it: of an Autark load, the layers it stored. */
async function onCanvas(feed: Feed): Promise<unknown> {
  if ("path" in feed) return normalizeFlowInput(feed);
  if ("tables" in feed) {
    const path = `load of ${feed.tables.map(({ name }) => name).join()}`;
    const layers = feed.tables.map(({ name, workspace }) => (
      { name, type: "points", geojson: held.outputs.zips.data, ...(workspace ? { workspace } : {}) }));
    OUTPUTS[path] = { dataType: "list", data: layers.map((data) => ({ dataType: "dict", data })) };
    return normalizeFlowInput({ path, dataType: "list" });
  }
  const circles: unknown[] = [];
  for (const each of "pool" in feed ? feed.pool : feed.view) circles.push(await onCanvas(each));
  const input = inputOf(circles);
  return normalizeFlowInput("pool" in feed ? await pooled(input) : input);
}

/** Every name a case gives a table, and others a document may try. */
const NAMES = [...new Set([
  ...CASES.flatMap(([, { tables }]) => tables.flat()),
  ...[0, 1, 2, 3, 4].flatMap((n) => [`input_${n}`, `input_${n}_1`, `input_${n}_2`, `east/input_${n}`, `input_${n}_input_0`, `input_${n}_input_1`]),
  "poly_4326", "roads", "east/parks", "table_osm",
])];

/** Those of them by which a map finds a table of what *circles* hold. */
async function found(circles: unknown[]): Promise<string[]> {
  const read = await readAutkCircles(inputOf(circles));
  return NAMES.filter((key) => {
    const [dataRef, workspace] = key.split("/").reverse();
    const map = { ...(workspace ? { workspace } : {}), layerRefs: [{ dataRef }] };
    // One it finds and cannot draw, as a table with no shapes, is there too.
    const { tables, unusable, emptyReason } = autkSourcesFrom(read, { map }, { noRows: true });
    return tables.includes(key) || (unusable.includes(key) && !(emptyReason && read.frames.length === 0));
  });
}

describe.each(CASES)("fed %s", (_name, c) => {
  test("a map of the page finds a table by each name of the case, and by no other", async () => {
    const circles: unknown[] = [];
    for (const feed of c.feeds) circles.push(await onCanvas(feed));

    expect((await found(circles)).sort()).toEqual(c.tables.flat().sort());
  });

  test("the server is answered those names, with the type of what each circle holds", async () => {
    const { tables, kinds } = await tablesFed(c.feeds);

    expect(tables.map(({ workspace, names }) => names.map((name) => (workspace ? `${workspace}/${name}` : name)))).toEqual(c.tables);
    expect(kinds).toEqual(c.kinds);
  });
});

test("an input nobody can read, a Data Pool's among them, names nothing", async () => {
  await expect(tablesFed([{ path: "gone" }])).rejects.toThrow();
  mockFetchData.mockRejectedValue(new Error("Failed to fetch file"));
  const logged = jest.spyOn(console, "error").mockImplementation(() => undefined);

  await expect(tablesFed([{ path: "zips" }])).rejects.toThrow("Failed to fetch file");
  await expect(tablesFed([{ pool: [{ path: "zips" }, { path: "counts" }] }])).rejects.toThrow("could not be read");
  logged.mockRestore();
});
