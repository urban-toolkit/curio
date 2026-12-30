/**
 * The "emptyIds" cases of contracts/autkGrammar.cases.json, run through the
 * node's own rule (contracts/autkGrammar.ts): a shade pass's column of ids that
 * a widget left empty names none, so each row is a building of its own.
 * backend/tests/test_agents/test_autk_shade_keys.py runs the same cases through
 * contracts.without_empty_ids, so the agents' document check takes what the
 * node runs, and holds what autk-grammar then says of each (`says`).
 */
import fs from "fs";
import path from "path";

import { withoutEmptyIds } from "../../contracts/autkGrammar";

const CASES: Array<{ name: string; spec: any; runs: any }> = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../contracts/autkGrammar.cases.json"), "utf8"),
).emptyIds;

describe("withoutEmptyIds", () => {
  test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, { spec, runs }) => {
    const came = JSON.stringify(spec);
    expect(withoutEmptyIds(spec)).toEqual(runs);
    expect(JSON.stringify(spec)).toBe(came);
  });

  test("a document that names every column of ids, or holds no pass, is the same object", () => {
    const named = CASES.find((c) => JSON.stringify(c.spec) === JSON.stringify(c.runs))!;
    for (const spec of [named.spec, { map: { layerRefs: [] } }, { compute: [null] }, { compute: "shade" }, {}, null, undefined, "shade"]) {
      expect(withoutEmptyIds(spec)).toBe(spec);
    }
  });
});
