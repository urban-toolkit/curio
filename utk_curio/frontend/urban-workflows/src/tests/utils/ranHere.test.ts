/**
 * What a node of a package only the dataflow's owner has tells the server, on
 * the canvas of someone with only the link, of the runs their tab made above
 * it (`ranHere`, utils/nodeRunRequest.ts). The server tells from them whether
 * anything above the node changed (backend link_package_nodes.py).
 *
 * - Each run its input came from is told as it was asked for, the nearest
 *   first, through every circle; what a browser made, by its step alone, and
 *   what an Autark loader loaded, by its document alone. A run that says
 *   nothing of what it was made of is not told.
 * - At most 200 are told, the nearest, as many as the server reads
 *   (`MAX_RAN_HERE`, node_exec.py). A run is kept as long as one that came
 *   from it, however often the nodes between ran since.
 * - Another dataflow opened in the tab starts them anew.
 */
import { JavaScriptInterpreter, type BrowserStep } from "../../JavaScriptInterpreter";
import { clearCurrentProject, setCurrentProject } from "../../registry/projectPackagesStore";

const SCRIPT = "curio.builtin/js-computation@1";
const ref = (path: string) => ({ path, dataType: "int" });

let gives = "";
let sent: any[] = [];
let opened = 0;
const realFetch = global.fetch;

beforeEach(() => {
  sent = [];
  (global as any).fetch = jest.fn(async (_url: string, init: { body: string }) => {
    sent.push(JSON.parse(init.body));
    return { ok: true, status: 200, json: async () => ({ stdout: [], stderr: "", output: ref(gives) }) };
  });
  // The runs are kept from one case to the next, so each opens a dataflow of its own.
  opened += 1;
  setCurrentProject(`flood-${opened}`, []);
});
afterEach(() => clearCurrentProject());
afterAll(() => {
  global.fetch = realFetch;
});

/** The node *nodeId* runs on *input* and gives the output *output*. */
function run(
  nodeId: string,
  output: string,
  input: unknown = "",
  asked: { code?: string; inputSlots?: number[]; resultOf?: BrowserStep; tells?: boolean; loads?: string } = {},
): Promise<unknown> {
  const { code = `return ${nodeId};`, inputSlots, resultOf, tells, loads } = asked;
  gives = output;
  return new Promise((resolve) => {
    new JavaScriptInterpreter().interpretCode(
      code, code, input as string, [], resolve, SCRIPT, nodeId, "A flood", jest.fn(),
      undefined, false, undefined, inputSlots, resultOf, tells, loads,
    );
  });
}

/** What the owner's node tells when it is asked for on *input*. */
async function told(input: unknown): Promise<any> {
  await run("depth", "", input, { tells: true });
  return sent[sent.length - 1].ranHere;
}
/** The outputs of the runs it tells of. */
const toldOf = async (input: unknown) => (await told(input))?.map((each: any) => each.output);

test("tells of each run its input came from, as it was asked for, the nearest first", async () => {
  await run("load", "load-1");
  await run("aside", "aside-1", ref("load-1"));
  await run("clean", "clean-1", ref("load-1"), { inputSlots: [0] });

  expect(await told(ref("clean-1"))).toEqual([
    {
      output: "clean-1", language: "javascript", code: "return clean;", nodeType: SCRIPT, nodeId: "clean",
      input: ref("load-1"), inputSlots: [0],
    },
    { output: "load-1", language: "javascript", code: "return load;", nodeType: SCRIPT, nodeId: "load", input: "" },
  ]);
});

test("tells of the runs of every circle", async () => {
  await run("load", "load-1");
  await run("rain", "rain-1");

  expect(await toldOf({ dataType: "outputs", data: [ref("load-1"), ref("rain-1")] })).toEqual(["load-1", "rain-1"]);
});

test.each(["tabs", "tab"])("tells of the runs above a node that goes by a Data Pool's %s", async (dataType) => {
  await run("load", "load-1");
  await run("rain", "rain-1");
  await run("summary", "summary-1", { dataType, data: [ref("load-1"), ref("rain-1")] });

  expect(await toldOf(ref("summary-1"))).toEqual(["summary-1", "load-1", "rain-1"]);
});

test.each([
  ["it stored", {}],
  ["stored already", { storedAs: "map-1" }],
])("tells of what a browser made by its step, without the rows %s, and of the runs above it", async (_what, stored) => {
  const step = { nodeType: "curio.builtin/autk-grammar@1", code: '{"data":[]}', input: ref("load-1"), inputSlots: [0] };
  await run("load", "load-1");
  await run("map", "map-1", "", { code: 'return {"rows":[1,2,3]};', resultOf: { ...step, ...stored } });

  const [map, ...above] = await told(ref("map-1"));
  expect(map).toEqual({
    output: "map-1", language: "javascript", code: "", nodeType: SCRIPT, nodeId: "map", input: "", resultOf: step,
  });
  expect(above.map((each: any) => each.output)).toEqual(["load-1"]);
});

test.each([
  ["compiled it to", "const a=[];return a"],
  ["compiled it to, however long", `return ${"3".repeat(100_000)};`],
])("tells of what an Autark loader loaded by its document, without the code the page %s", async (_what, code) => {
  const loads = '{"data":[{"type":"heatmap","joinDataRef":"input_0"}]}';
  await run("rain", "rain-1");
  await run("wells", "wells-1", ref("rain-1"), { code, loads });

  const [wells, ...above] = await told(ref("wells-1"));
  expect(wells).toEqual({
    output: "wells-1", language: "javascript", code: "", nodeType: SCRIPT, nodeId: "wells", input: ref("rain-1"), loads,
  });
  expect(above.map((each: any) => each.output)).toEqual(["rain-1"]);
});

test.each([
  ["rows that no output holds", { dataType: "dataframe", data: { rain: [3] } }, "return clean;"],
  ["code as long as rows are", ref("load-1"), `return ${"3".repeat(100_000)};`],
])("tells of no run asked for with %s", async (_what, input, code) => {
  await run("load", "load-1");
  await run("clean", "clean-1", input, { code });

  expect(await told(ref("clean-1"))).toEqual([]);
});

test("tells of the 200 runs nearest to it", async () => {
  await run("load", "out-0");
  for (let step = 1; step <= 205; step += 1) await run(`step${step}`, `out-${step}`, ref(`out-${step - 1}`));

  expect(await toldOf(ref("out-205"))).toEqual(Array.from({ length: 200 }, (_, back) => `out-${205 - back}`));
});

test("tells of a run above for as long as what came from it, however often that ran since", async () => {
  await run("load", "load-1");
  for (let time = 1; time <= 300; time += 1) await run("clean", `clean-${time}`, ref("load-1"));

  expect(await toldOf(ref("clean-300"))).toEqual(["clean-300", "load-1"]);
  expect(await toldOf(ref("clean-1"))).toEqual([]);
});

test("tells of no run once another dataflow is open in the tab", async () => {
  await run("load", "load-1");
  expect(await toldOf(ref("load-1"))).toEqual(["load-1"]);

  setCurrentProject("another", []);
  expect(await toldOf(ref("load-1"))).toEqual([]);
});
