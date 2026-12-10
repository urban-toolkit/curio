/**
 * Duplicate scenario (#662) from one table of cases,
 * `utils/scenarios/duplicateScenario.cases.json`. The Dataflow Builder's
 * `scenario.duplicate` reads the same table through the backend's twin
 * (`utk_curio/backend/tests/test_scenario_catalog/test_duplicate_scenario.py`),
 * so it puts a copy and makes its scenario as the In project card's Duplicate
 * scenario does. The module is read inside each test, so a checkout without
 * it fails each test on its own.
 */
import cases from "../../utils/scenarios/duplicateScenario.cases.json";
import type { Scenario } from "../../utils/scenarios/scenarioModel";

type Placed = { id: string; x: number; y: number; height: number };

type Case = {
  name: string;
  scenarios: Scenario[];
  scenario: string;
  placed: Placed[];
  ids: [string, string][];
  id: string;
  given?: string;
  expected: { offset: { x: number; y: number }; scenario: Scenario };
};

type Rule = {
  duplicateOffset: (placed: Array<Pick<Placed, "y" | "height">>) => { x: number; y: number };
  scenarioCopy: (
    scenarios: readonly Scenario[],
    scenario: Scenario,
    options: { id: string; ids: ReadonlyMap<string, string>; placed: readonly Placed[]; name?: string },
  ) => Scenario;
};

const rule = (): Rule => require("../../utils/scenarios/duplicateScenario");

const table = cases.cases as unknown as Case[];

describe("the shared duplicate scenario cases", () => {
  test.each(table.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const { duplicateOffset, scenarioCopy } = rule();
    const scenario = c.scenarios.find((s) => s.id === c.scenario)!;
    const members = c.placed.filter((n) => scenario.nodes.includes(n.id));
    expect(duplicateOffset(members)).toEqual(c.expected.offset);
    const before = JSON.stringify(c.scenarios);
    const twin = scenarioCopy(c.scenarios, scenario, {
      id: c.id,
      ids: new Map(c.ids),
      placed: c.placed,
      ...(c.given === undefined ? {} : { name: c.given }),
    });
    expect(twin).toStrictEqual(c.expected.scenario);
    // The list it reads is left as it was.
    expect(JSON.stringify(c.scenarios)).toBe(before);
  });

  test("the copy's shared context is a list of its own", () => {
    const { scenarioCopy } = rule();
    const c = table[0];
    const scenario = c.scenarios.find((s) => s.id === c.scenario)!;
    const twin = scenarioCopy(c.scenarios, scenario, { id: c.id, ids: new Map(c.ids), placed: c.placed });
    expect(twin.context).toEqual(scenario.context);
    expect(twin.context).not.toBe(scenario.context);
  });
});
