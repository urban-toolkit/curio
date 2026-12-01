/**
 * How a scenario's name is read, run on the cases in
 * contracts/scenarioNames.cases.json through the canvas's rule
 * (contracts/scenarioNames.ts) and the check that refuses a name another
 * scenario of the set reads as (scenarioNameProblem,
 * utils/scenarios/scenarioEdits.ts). backend/tests/test_agents/test_scenario_name_cases.py
 * runs the same file through the agents' (labels.scenario_key, and
 * plan_scenarios.name_taken, which a plan's scenarios meet), so the canvas and
 * the agents read two names alike, or apart, by one rule. On main the canvas
 * read a name with its ends trimmed and lowercased: a run of spaces inside,
 * a no-break space or a sharp s read apart there and alike to the agents.
 */
import fs from "fs";
import path from "path";

import { scenarioNameProblem } from "../../utils/scenarios/scenarioEdits";
import type { Scenario, ScenarioSet } from "../../utils/scenarios/scenarioModel";

const CONTRACTS = path.join(__dirname, "../../contracts");

type KeyCase = { name: string; given: string; key: string };
type PairCase = { name: string; names: [string, string] };

const CASES: { keys: KeyCase[]; alike: PairCase[]; apart: PairCase[] } = JSON.parse(
  fs.readFileSync(path.join(CONTRACTS, "scenarioNames.cases.json"), "utf8"),
);

/** Loaded when a test runs, so a checkout without it fails each test on its own. */
const rule = () => require("../../contracts/scenarioNames") as { scenarioNameKey: (name: string) => string };

const SET: ScenarioSet = { id: "park", name: "Park shade" };

/** A scenario of the set named *name*. */
function named(name: string, id = "held"): Scenario {
  return { id, name, color: "#3567c7", nodes: [id], set: SET.id };
}

describe("the cases", () => {
  test("hold names that read alike and names that read apart", () => {
    expect(CASES.keys.length).toBeGreaterThan(0);
    expect(CASES.alike.length).toBeGreaterThan(0);
    expect(CASES.apart.length).toBeGreaterThan(0);
  });
});

describe("a scenario's name, as the rule reads it", () => {
  test.each(CASES.keys.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    expect(rule().scenarioNameKey(c.given)).toBe(c.key);
  });
});

describe("a name another scenario of the set reads as", () => {
  test.each(CASES.alike.map((c) => [c.name, c] as const))("is refused: %s", (_name, c) => {
    const [held, typed] = c.names;
    expect(scenarioNameProblem([named(held)], [SET], SET.id, typed)).toContain(`"${held}" is already a scenario`);
    expect(scenarioNameProblem([named(typed)], [SET], SET.id, held)).toContain(`"${typed}" is already a scenario`);
    // Its own name is the scenario's to keep, as it is renamed.
    expect(scenarioNameProblem([named(held)], [SET], SET.id, typed, "held")).toBeNull();
    expect(rule().scenarioNameKey(held)).toBe(rule().scenarioNameKey(typed));
  });

  test.each(CASES.apart.map((c) => [c.name, c] as const))("is not, and a name that reads apart is taken: %s", (_name, c) => {
    const [held, typed] = c.names;
    expect(scenarioNameProblem([named(held)], [SET], SET.id, typed)).toBeNull();
    expect(scenarioNameProblem([named(typed)], [SET], SET.id, held)).toBeNull();
    expect(rule().scenarioNameKey(held)).not.toBe(rule().scenarioNameKey(typed));
  });
});
