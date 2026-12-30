/**
 * Do the shipped texts about a shadow step say what happens to a building part
 * with no `height` tag?
 *
 * The shadow steps of three test dataflows, which examples 06, 07 and 38 held
 * before the Shade package's nodes, read every building's
 * `properties.height` with `required: true`, so autk-grammar would leave out a
 * building whose height is not a number. Curio hands a pass every building part
 * at the height autk-map draws for it (`withDefaultHeight`), so the shader reads
 * every part and no Autark compute meets a building with no height. The texts
 * say the same:
 * - no text of their dataflows says a building is skipped;
 * - each shadow step's goal, which an agent reads when the example is a worked
 *   example, gives the heights the code gives, and so does USAGE's "Compute
 *   passes", whose shader is the test dataflow's;
 * - so do the walkthroughs of examples 06, 07 and 38, whose Measure Shade nodes
 *   read the same heights;
 * - a text that gives a building its OpenStreetMap height (a scenario's
 *   description, a walkthrough) also gives what a part without one gets;
 * - no line of the worked-examples index says a compute fills a missing
 *   height (#757).
 */
import * as fs from "fs";
import * as path from "path";

import { METRES_PER_LEVEL, deriveBuildingHeight } from "../../../utils/buildingHeight";
import { REFERENCE_PATTERN } from "../../../utils/references/codeReferences";

const REPO_ROOT = path.join(__dirname, "..", "..", "..", "..", "..", "..", "..");
const EXAMPLES = path.join(REPO_ROOT, "docs", "examples");
const WORKED_EXAMPLES_INDEX = path.join(REPO_ROOT, "agents", "agent.curio.builtin@1", "examples.md");

/** The shipped dataflows with shadow steps, and how many each has. */
const SHADOW_DATAFLOWS: [string, string, number][] = [
    ["the WGSL pass", "dataflows/autark-grammar-wgsl-pass", 1],
    ["the WGSL pass set by a widget", "dataflows/autark-grammar-wgsl-widget", 1],
    ["the WGSL passes of two workspaces", "dataflows/autark-grammar-two-workspaces", 1],
];

/** The dataflows whose texts give a building's height: those, and the examples that measure shade from the same heights. */
const HEIGHT_DATAFLOWS: [string, string][] = [
    ...SHADOW_DATAFLOWS.map(([label, stem]): [string, string] => [label, stem]),
    ["example 06", "06-back-bay-road-sunlight"],
    ["example 07", "07-autark-gpu-shader"],
    ["example 38", "38-autark-solstice-sun-two-cities"],
];

/** Words that say a building is not counted. */
const LEFT_OUT = /\b(skip(s|ped)?|drop(s|ped)?|omit(s|ted)?|exclude[sd]?|left out|leaves? out)\b/i;

/** Words that give a building its OpenStreetMap height. */
const OSM_HEIGHT = /\b(OSM|OpenStreetMap)\W+height/i;

/** Words that say a building reaches a compute with no height. */
const MISSING_HEIGHT = /\bmissing heights?\b|\bheights? (are |is )?(filled|skipped|dropped)\b/i;

/** The heights Curio gives a building part with no `height` tag, as the texts state them. */
const HEIGHT_RULE = [`${METRES_PER_LEVEL} m each`, `${deriveBuildingHeight({})} m above its base`];

function dataflow(stem: string): any {
    return JSON.parse(fs.readFileSync(path.join(EXAMPLES, `${stem}.json`), "utf-8")).dataflow;
}

/** A dataflow's walkthrough, its lines joined; a test dataflow has none. */
function walkthrough(stem: string): string {
    const file = path.join(EXAMPLES, `${stem}.md`);
    return fs.existsSync(file) ? fs.readFileSync(file, "utf-8").replace(/\s+/g, " ") : "";
}

/** USAGE's "Compute passes", its lines joined. */
function computePasses(): string {
    const [, section] = fs.readFileSync(path.join(REPO_ROOT, "docs", "USAGE.md"), "utf-8").split("\n### Compute passes\n");
    return section.split("\n### ")[0].replace(/\s+/g, " ");
}

/** A node's spec, its `[!! ... !!]` references read as null. */
function spec(node: any): any {
    try {
        return JSON.parse(String(node.content || "{}").replace(new RegExp(REFERENCE_PATTERN, "g"), "null"));
    } catch {
        return {};
    }
}

/** The nodes whose batched compute reads every building's height with `required: true`. */
function shadowSteps(stem: string): any[] {
    return dataflow(stem).nodes.filter((node: any) =>
        (spec(node).compute ?? []).some((pass: any) =>
            Object.values(pass?.uniforms ?? {}).some((uniform: any) =>
                uniform?.fromFeature?.iterate === "batched"
                && uniform.fromFeature.path === "properties.height"
                && uniform.fromFeature.required === true)));
}

/** What the dataflow says in words: its name, task and description, its nodes' goals, its scenarios' names and descriptions. */
function texts(stem: string): string[] {
    const flow = dataflow(stem);
    return [
        flow.name, flow.task, flow.description,
        ...flow.nodes.map((node: any) => node.goal),
        ...(flow.scenarios ?? []).flatMap((scenario: any) => [scenario.name, scenario.description]),
    ].filter((text: unknown): text is string => typeof text === "string" && text !== "");
}

test.each(HEIGHT_DATAFLOWS)("no text of %s's dataflow says a building is skipped", (_label, stem) => {
    expect(texts(stem).filter((text) => LEFT_OUT.test(text))).toEqual([]);
});

test("the shadow step the guide teaches with and the guide give every building part the height Curio gives it", () => {
    const steps = shadowSteps("dataflows/autark-grammar-wgsl-pass");
    expect(steps).toHaveLength(1);
    const goal: string = steps[0].goal ?? "";
    const doc = computePasses();
    expect(doc).toContain("Curio gives every building part a height");
    expect(doc).toContain("so none is dropped here");
    expect(goal.toLowerCase()).toContain("every building part");
    for (const words of HEIGHT_RULE) {
        expect(doc).toContain(words);
        expect(goal).toContain(words);
    }
});

test.each([
    ["example 06", "06-back-bay-road-sunlight"], ["example 07", "07-autark-gpu-shader"], ["example 38", "38-autark-solstice-sun-two-cities"],
])("the walkthrough of %s gives every building part the height Curio gives it", (_label, stem) => {
    // Their shadow steps are Measure Shade nodes: no WGSL pass is left in them.
    expect(shadowSteps(stem)).toEqual([]);
    const doc = walkthrough(stem);
    expect(doc).toContain("Every building part casts shade.");
    for (const words of HEIGHT_RULE) expect(doc).toContain(words);
});

test.each(SHADOW_DATAFLOWS)("every shadow step of %s gives every building part the height Curio gives it", (_label, stem, count) => {
    const steps = shadowSteps(stem);
    expect(steps).toHaveLength(count);
    for (const step of steps) {
        const goal: string = step.goal ?? "";
        expect(goal.toLowerCase()).toContain("every building part");
        for (const words of HEIGHT_RULE) expect(goal).toContain(words);
    }
});

test.each(HEIGHT_DATAFLOWS)("a text of %s that gives a building its OpenStreetMap height gives what a part without one gets", (_label, stem) => {
    const said = [...texts(stem), walkthrough(stem)].filter((text) => OSM_HEIGHT.test(text));
    for (const text of said) {
        for (const words of HEIGHT_RULE) expect(text).toContain(words);
    }
});

test("no line of the worked-examples index says a compute meets a building with no height", () => {
    const lines = fs.readFileSync(WORKED_EXAMPLES_INDEX, "utf-8").split("\n");
    expect(lines.filter((line) => MISSING_HEIGHT.test(line))).toEqual([]);
});
