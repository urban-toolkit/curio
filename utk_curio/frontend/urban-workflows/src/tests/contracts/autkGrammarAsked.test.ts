/**
 * The "asked" cases of contracts/autkGrammar.cases.json, run through the
 * node's own rule (contracts/autkGrammar.ts `withLayersFound`): a map asks an
 * input for a layer by its kind, or for one the input may lack, in a text its
 * chips write (`askedText`), and the run draws the layer the input has, or
 * leaves it out. backend/tests/test_agents/test_autk_layers_asked.py runs the
 * same cases through contracts.with_layers_found, for the agents' document
 * check.
 */
import fs from "fs";
import path from "path";

import { withLayersFound, type InputLayer } from "../../contracts/autkGrammar";

type Carried = InputLayer & { workspace?: string };
type Case = { name: string; spec: any; layers: Record<string, Carried[]> | null; runs: any; missing: unknown; unread: unknown[] };

const CASES: Case[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../contracts/autkGrammar.cases.json"), "utf8"),
).asked;

describe("withLayersFound", () => {
  test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, { spec, layers, runs, missing, unread }) => {
    const came = JSON.stringify(spec);
    const found = withLayersFound(spec, (input, workspace) =>
      (layers === null ? null : (layers[input] ?? []).filter((layer) => layer.workspace === workspace)));
    expect(found).toEqual({ spec: runs, missing, unread });
    expect(JSON.stringify(spec)).toBe(came);
  });

  test("a document that asks for no layer is the same object", () => {
    const named = CASES.find((c) => JSON.stringify(c.spec) === JSON.stringify(c.runs))!;
    for (const spec of [named.spec, { plot: { dataRef: "input_0" } }, { map: null }, {}, null, undefined]) {
      expect(withLayersFound(spec, () => []).spec).toBe(spec);
    }
  });
});
