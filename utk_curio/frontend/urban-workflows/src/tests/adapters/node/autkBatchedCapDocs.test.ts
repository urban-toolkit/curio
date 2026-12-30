/**
 * Does the guide say how many features autk-grammar packs into a batched
 * compute?
 *
 * USAGE's "Compute passes" says the runtime stacks every source feature's
 * values into the arrays the shader loops over, and names no cap. autk-grammar packs as
 * many features as a pass's largest array fits in one storage buffer binding:
 * eight f32 per feature for a matrix entry such as the buildings' `ring`. The
 * binding size is read from the installed package's type declarations, so a
 * grammar that packs fewer building parts than a shipped dataflow batches fails
 * here, and so does a guide that names a cap again (#757).
 */
import * as fs from "fs";
import * as path from "path";

const REPO_ROOT = path.join(__dirname, "..", "..", "..", "..", "..", "..", "..");
const GUIDE = path.join(REPO_ROOT, "docs", "USAGE.md");
const GRAMMAR_TYPES = path.resolve(
    __dirname, "../../../../node_modules/@urban-toolkit/autk-grammar/dist/index.d.ts",
);

/** Bytes a feature takes in a batched matrix entry: its bounding box, eight f32. */
const BOX_BYTES = 8 * 4;
/**
 * The largest batched building-part count the guide's claim covers. No shipped
 * shader batches more: Back Bay's, in the test dataflows
 * autark-grammar-wgsl-widget and autark-grammar-two-workspaces, is the largest, 2102.
 */
const MOST_BATCHED_PARTS = 2120;

function grammarBindingSize(): number {
    const types = fs.readFileSync(GRAMMAR_TYPES, "utf-8");
    const match = types.match(/export declare const STORAGE_BUFFER_BINDING_SIZE = (\d+);/);
    if (!match) throw new Error("autk-grammar's index.d.ts declares no STORAGE_BUFFER_BINDING_SIZE");
    return Number(match[1]);
}

/** USAGE's "Compute passes": from its heading to the next one, its lines joined. */
function computePasses(): string {
    const guide = fs.readFileSync(GUIDE, "utf-8");
    const [, section] = guide.split("\n### Compute passes\n");
    if (!section) throw new Error("USAGE.md has no \"Compute passes\"");
    return section.split("\n### ")[0].replace(/\s+/g, " ");
}

test("the guide says a batched compute packs every source feature, and names no cap", () => {
    const doc = computePasses();
    expect(doc).toContain("the runtime stacks every source feature's values");
    expect(doc).not.toMatch(/\bcap(s|ped)?\b/i);
});

test("autk-grammar packs every building part a shipped dataflow batches", () => {
    expect(Math.floor(grammarBindingSize() / BOX_BYTES)).toBeGreaterThanOrEqual(MOST_BATCHED_PARTS);
});
