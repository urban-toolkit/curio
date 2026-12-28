/**
 * What a play posts, against what a run on the server sends. An owner's kept
 * output is found again, when the dataflow reopens, by a key of both
 * (`runs/kept.py` `step_key`), so they must agree. The cases are in
 * `providers/flow/playCode.cases.json`, which
 * `utk_curio/backend/tests/test_runs/test_play_code_cases.py` reads too.
 */
import cases from "../../providers/flow/playCode.cases.json";
import { reuseFor } from "../../providers/flow/serverRunSteps";
import { playIndent } from "../../PythonInterpreter";
import { executionInputRef } from "../../utils/flowOutputRef";

describe("what a play posts", () => {
  test.each(cases.code.map((c) => [c.name, c]))("the code: %s", (_name, c) => {
    expect(playIndent(c.code)).toBe(c.posted);
  });

  test.each(cases.inputs.map((c) => [c.name, c]))("the input: %s", (_name, c) => {
    expect(executionInputRef(c.canvas)).toEqual(c.posted);
  });
});

describe("what the owner's play gives the server of the node above, which the run hands the played node", () => {
  const position = { x: 0, y: 0 };
  const nodes = [
    { id: "above", position, data: { output: { code: "success", content: "" } } },
    { id: "played", position, data: {} },
  ];
  const edges = [{ id: "e", source: "above", target: "played" }];
  const gathering = cases.inputs.filter((c) => /^a (Data Pool|Simple View) of several inputs/.test(c.name));

  test("there are cases of several inputs", () => expect(gathering).toHaveLength(3));

  test.each(gathering.map((c) => [c.name, c]))("%s", (_name, c) => {
    const outputs: any[] = [{ nodeId: "above", output: c.canvas }];
    expect(reuseFor("played", nodes, edges, new Map(), outputs)).toEqual({ above: c.engine });
  });
});
