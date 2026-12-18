/**
 * The page makes DuckDB-Wasm's databases fail what a failed worker owed, and
 * end that worker, by changing the `AsyncDuckDB` class it imports
 * (adapters/node/autkDbClose `failWhatFailedWorkersOwe`): the class autk-db
 * makes each of its databases from. Curio does not declare DuckDB-Wasm, which
 * is autk-db's dependency, so the change reaches autk-db's databases only
 * while both import one copy of it. This fails once autk-db gets a copy of
 * its own.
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

describe("DuckDB-Wasm, which the page changes for autk-db's databases", () => {
    it("is one copy: the one autk-db imports is the one Curio's code imports", () => {
        const autkDb = packageFolder(PAGE_MODULE, "@urban-toolkit/autk-db");
        const curios = createRequire(PAGE_MODULE).resolve("@duckdb/duckdb-wasm");
        const autkDbs = createRequire(path.join(autkDb, "package.json")).resolve("@duckdb/duckdb-wasm");

        expect(fs.realpathSync(autkDbs)).toBe(fs.realpathSync(curios));
    });
});
