/**
 * The page makes DuckDB-Wasm's databases fail what a failed worker owed, and
 * end that worker, by changing the `AsyncDuckDB` class it imports
 * (adapters/node/autkDbClose `failWhatFailedWorkersOwe`): the class autk-db
 * makes each of its databases from. Curio does not declare DuckDB-Wasm, which
 * is autk-db's dependency, so the change reaches autk-db's databases only
 * while both import one copy of it. These fail once autk-db installs a copy
 * of its own in its folder, and once the build of autk-db the page bundles
 * holds a copy inside itself, as autk-db's UMD build does, rather than import
 * DuckDB-Wasm by its name.
 */
import * as fs from "fs";
import { createRequire } from "module";
import * as path from "path";

/** The module of Curio's that imports DuckDB-Wasm. */
const PAGE_MODULE = path.join(__dirname, "../../adapters/node/autkDbClose.ts");

/** The folder of the package *name*, as *file* imports it: the nearest above its entry with a package.json of that name. */
function packageFolder(file: string, name: string): string {
    const entry = createRequire(file).resolve(name);
    for (let folder = path.dirname(entry); folder !== path.dirname(folder); folder = path.dirname(folder)) {
        const manifest = path.join(folder, "package.json");
        if (fs.existsSync(manifest) && JSON.parse(fs.readFileSync(manifest, "utf8")).name === name) return folder;
    }
    throw new Error(`${name}, which ${file} imports as ${entry}, has no package.json of its own above it`);
}

/**
 * The file of autk-db's the page bundles: the build its package names for a
 * browser that imports it as a module, as webpack resolves it for the page.
 */
function autkDbBrowserBuild(): string {
    const folder = packageFolder(PAGE_MODULE, "@urban-toolkit/autk-db");
    const manifest = JSON.parse(fs.readFileSync(path.join(folder, "package.json"), "utf8"));
    const entry = manifest.exports?.["."]?.browser?.import?.default;
    if (typeof entry !== "string") {
        throw new Error(`autk-db names no browser build it is imported as a module by: ${JSON.stringify(manifest.exports)}`);
    }
    return path.join(folder, entry);
}

/**
 * What keeps *code*, a build of autk-db's, from making its databases with the
 * DuckDB-Wasm the page changes: it does not import DuckDB-Wasm by its name,
 * or it holds DuckDB-Wasm's own code, which names how each request fails
 * (`promiseRejecter`, the field the page's change reads).
 */
function bundlingProblems(code: string): string[] {
    const problems: string[] = [];
    if (!/(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*)["']@duckdb\/duckdb-wasm["']/.test(code)) {
        problems.push("it does not import @duckdb/duckdb-wasm");
    }
    if (code.includes("promiseRejecter")) problems.push("it holds a copy of DuckDB-Wasm");
    return problems;
}

/** DuckDB-Wasm's request, as a build that holds a copy of DuckDB-Wasm holds it. */
const BUNDLED_REQUEST =
    "var a=class{constructor(e,r){this.type=e,this.data=r,this.promise=new Promise((t,o)=>{this.promiseResolver=t,this.promiseRejecter=o})}};";

describe("DuckDB-Wasm, which the page changes for autk-db's databases", () => {
    it("is one copy: the one autk-db imports is the one Curio's code imports", () => {
        const autkDb = packageFolder(PAGE_MODULE, "@urban-toolkit/autk-db");
        const curios = createRequire(PAGE_MODULE).resolve("@duckdb/duckdb-wasm");
        const autkDbs = createRequire(path.join(autkDb, "package.json")).resolve("@duckdb/duckdb-wasm");

        expect(fs.realpathSync(autkDbs)).toBe(fs.realpathSync(curios));
    });

    it("is imported by its name by the build of autk-db the page bundles, which holds no copy of it", () => {
        expect(bundlingProblems(fs.readFileSync(autkDbBrowserBuild(), "utf8"))).toEqual([]);
    });

    it("is told apart from a copy a build of autk-db holds, whether or not it imports it too", () => {
        expect(bundlingProblems(`${BUNDLED_REQUEST}export{a as WorkerTask};`)).toEqual([
            "it does not import @duckdb/duckdb-wasm",
            "it holds a copy of DuckDB-Wasm",
        ]);
        expect(bundlingProblems(`import * as l from "@duckdb/duckdb-wasm";${BUNDLED_REQUEST}`)).toEqual([
            "it holds a copy of DuckDB-Wasm",
        ]);
        // As autk-db's build imports it today.
        expect(bundlingProblems('import * as l from "@duckdb/duckdb-wasm";var d=new l.AsyncDuckDB(new l.VoidLogger(),w);')).toEqual([]);
    });
});
