/**
 * The test package `test.garden-plans@1`, whose nodes hold documents of its own
 * grammars, listed as `GET /api/packages` lists it, for a suite that registers
 * it as the app does (`tests/_support/garden_plans.py` is the server's).
 */
import fs from "fs";
import path from "path";
import { listedPackage } from "./shippedPackages";

const FOLDER = path.resolve(__dirname, "../../../../../backend/tests/test_frontend/packages/test.garden-plans@1");
const read = (name: string) => fs.readFileSync(path.join(FOLDER, name), "utf8");

/** Its nodes, as the palette writes their types. */
export const GARDEN_PLAN = "test.garden-plans/garden-plan@1";
export const SOWING_DAYS = "test.garden-plans/sowing-days@1";

/** The rules of the plan of a garden, or of the days to sow it. */
export const gardenRules = (grammar = "garden-plan") => JSON.parse(read(`grammars/${grammar}.schema.json`));

/** The document a new Garden Plan opens with. */
export const gardenStarter = () => read("sources/garden-plan.json");

/** The package, as the listing gives it: the rules of each grammar as text. */
export function gardenPlans(): any {
  const manifest = JSON.parse(read("manifest.json"));
  const listed = listedPackage(manifest);
  return {
    ...listed,
    templates: listed.templates.map((template: any) => ({ ...template, hasGrammar: true })),
    grammars: Object.fromEntries(
      Object.entries<any>(manifest.grammars).map(([id, { schema, run }]) => [id, { run, rules: JSON.stringify(JSON.parse(read(schema))) }]),
    ),
  };
}
