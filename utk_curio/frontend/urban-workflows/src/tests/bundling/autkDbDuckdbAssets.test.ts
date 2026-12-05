/**
 * autk-db picks DuckDB's worker and wasm beside a base URL, `import.meta.url`
 * unless its init() is given another, which webpack turns into the module's
 * file:// path, so the worker was asked to importScripts a file:// URL and every
 * Autark map and plot hung. The loader writes the URLs literally again, so
 * webpack emits and serves the files, and the file:// base picks them.
 *
 * Run against the autk-db this checkout installs, so a new autk-db that no
 * longer has the rewritten shape fails here, not in a browser.
 *
 * It also hands every database the page's one download of DuckDB's module:
 * three maps fetching the 36 MB module at once failed two of them on a cache
 * that could not hold it (net::ERR_CACHE_WRITE_FAILURE in a private window).
 */
import * as fs from "fs";
import * as path from "path";

const { rewriteDuckdbAssetUrls, SHARED_MODULE_SOURCE } = require("../../../webpack/autkDbDuckdbAssets.js");

const BROWSER_BUILD = path.join(
    __dirname, "../../../node_modules/@urban-toolkit/autk-db/dist/browser.js",
);

const FILES = [
    "./duckdb-mvp.wasm",
    "./duckdb-browser-mvp.worker.js",
    "./duckdb-eh.wasm",
    "./duckdb-browser-eh.worker.js",
];

/**
 * A DuckDB file named beside any base but import.meta.url: the comma, then
 * anything but import.meta.url and the closing parenthesis, white space
 * around it or not. The white space is read inside the lookahead, so it
 * cannot give back the space before import.meta.url and let the lookahead
 * pass on " import.meta.url".
 */
const NAMED_BESIDE_ANOTHER_BASE = /"\.\/duckdb-[\w.-]+",(?!\s*import\.meta\.url\s*\))[^)]*\)/;

describe("the check for a DuckDB file named beside another base", () => {
    it.each([
        '"./duckdb-mvp.wasm", location.href)',
        '"./duckdb-mvp.wasm",assetBase)',
        '"./duckdb-browser-eh.worker.js", e)',
    ])("flags %s", (named) => {
        expect(named).toMatch(NAMED_BESIDE_ANOTHER_BASE);
    });

    it.each([
        '"./duckdb-mvp.wasm", import.meta.url)',
        '"./duckdb-mvp.wasm",import.meta.url)',
        '"./duckdb-browser-eh.worker.js",  import.meta.url )',
    ])("passes %s", (named) => {
        expect(named).not.toMatch(NAMED_BESIDE_ANOTHER_BASE);
    });
});

describe("autk-db's DuckDB files, as webpack sees them", () => {
    const source = fs.readFileSync(BROWSER_BUILD, "utf8");
    const out = rewriteDuckdbAssetUrls(source);
    const region = out.match(/\/\/#region src\/duckdb-browser\.ts[\s\S]*?\/\/#endregion/)![0];

    it("names every file with import.meta.url, the form webpack emits as an asset", () => {
        for (const file of FILES) {
            expect(region).toContain(`new URL("${file}", import.meta.url)`);
        }
    });

    it("leaves no DuckDB file named beside another base", () => {
        expect(region).not.toMatch(NAMED_BESIDE_ANOTHER_BASE);
    });

    it("picks the files webpack serves when import.meta.url is the file:// path webpack leaves", () => {
        const beside = region.match(/if \((\w+)\.startsWith\("file:"\)\) return (\w+)\(\1\);/)!;
        expect(beside).not.toBeNull();
        const picker = region.match(new RegExp(`function ${beside[2]}\\(\\w+\\) \\{[\\s\\S]*?\\n\\}`))![0];
        // webpack makes each new URL("<file>", import.meta.url) the URL of the asset it serves.
        const served = picker.replace(
            /new URL\(("\.\/duckdb-[\w.-]+"), import\.meta\.url\)/g,
            (_: string, file: string) => `new URL(${file}, "https://curio.example.org/static/")`,
        );
        // eslint-disable-next-line no-new-func
        const bundles = new Function(`${served}\nreturn ${beside[2]}("file:///build/node_modules/@urban-toolkit/autk-db/dist/browser.js");`)();
        expect(bundles).toEqual({
            mvp: {
                mainModule: "https://curio.example.org/static/duckdb-mvp.wasm",
                mainWorker: "https://curio.example.org/static/duckdb-browser-mvp.worker.js",
            },
            eh: {
                mainModule: "https://curio.example.org/static/duckdb-eh.wasm",
                mainWorker: "https://curio.example.org/static/duckdb-browser-eh.worker.js",
            },
        });
    });

    it("hands the worker the backend address the page resolved", () => {
        // The worker starts from a blob that only runs importScripts, so the
        // blob is where the page's address reaches duckdbExtensionMirror.js.
        const template = region.match(/new Blob\(\[(`[^`]*`)\]/)![1];
        const bundle = template.match(/JSON\.stringify\((\w+)\.mainWorker\)/)![1];
        const g = globalThis as any;
        g.__curioBackendUrl = "https://curio.example.org/app/api";
        const chosen = { mainWorker: "https://curio.example.org/app/worker.js" };
        try {
            // eslint-disable-next-line no-new-func
            const blob = new Function(bundle, `return ${template};`)(chosen);
            expect(blob).toBe(
                'self.__curioBackendUrl = "https://curio.example.org/app/api";' +
                'importScripts("https://curio.example.org/app/worker.js");',
            );
        } finally {
            delete g.__curioBackendUrl;
        }
    });

    it("hands every database the page's one download of DuckDB's module", () => {
        expect(region).toContain(SHARED_MODULE_SOURCE);
        expect(region).toMatch(/\.instantiate\(await __curioSharedDuckdbModule\(\w+\.mainModule\)\)/);
        expect(region).not.toMatch(/\.instantiate\(\w+\.mainModule\)/);
    });

    it("changes nothing outside DuckDB's file selection", () => {
        const before = source.replace(/\/\/#region src\/duckdb-browser\.ts[\s\S]*?\/\/#endregion/, "");
        const after = out.replace(/\/\/#region src\/duckdb-browser\.ts[\s\S]*?\/\/#endregion/, "");
        expect(after).toBe(before);
    });
});

describe("a build it does not recognise", () => {
    // A region of the shape the loader rewrites, with the files *named* beside the base.
    const picker = (named: string[]) => "function U(e) {\n\treturn {\n" +
        named.map((file) => `\t\tx: new URL(/* @vite-ignore */ "./${file}", e).href,\n`).join("") + "\t};\n}\n";
    const choice = 'function re(e = {}, t = import.meta.url) {\n\tif (t.startsWith("file:")) return U(t);\n}\n';
    const blob = "const b = new Blob([`importScripts(${JSON.stringify(t.mainWorker)});`]);\n";
    const region = (body: string) => `//#region src/duckdb-browser.ts\n${body}//#endregion\n`;

    it("fails the build instead of shipping a map that hangs", () => {
        expect(() => rewriteDuckdbAssetUrls("export const x = 1;\n")).toThrow(/autkDbDuckdbAssets/);
        expect(() => rewriteDuckdbAssetUrls(
            region("function S() { return {}; }\n"),
        )).toThrow(/no longer picks the files beside autk-db/);
        expect(() => rewriteDuckdbAssetUrls(
            region(choice),
        )).toThrow(/no function U/);
        expect(() => rewriteDuckdbAssetUrls(
            region(picker([]) + choice),
        )).toThrow(/no DuckDB asset URL/);
        expect(() => rewriteDuckdbAssetUrls(
            region(picker(["duckdb-eh.wasm", "duckdb-browser-eh.worker.js"]) + choice),
        )).toThrow(/no URL of duckdb-mvp\.wasm, duckdb-browser-mvp\.worker\.js/);
        const all = FILES.map((file) => file.slice(2));
        expect(() => rewriteDuckdbAssetUrls(
            region(picker(all) + choice),
        )).toThrow(/no importScripts blob/);
        expect(() => rewriteDuckdbAssetUrls(
            region(picker(all) + choice + blob),
        )).toThrow(/instantiate/);
    });
});

describe("the page's one download of DuckDB's module", () => {
    /** The helper the region carries, on a fetch, URL and Blob of the test's. */
    function sharedModule(fetchImpl: jest.Mock) {
        const made: string[] = [];
        const url = { createObjectURL: (blob: { type: string }) => { made.push(blob.type); return `blob:module-${made.length}`; } };
        class FakeBlob {
            type: string;
            constructor(_parts: unknown[], options: { type: string }) { this.type = options.type; }
        }
        // eslint-disable-next-line no-new-func
        const shared = new Function("fetch", "URL", "Blob", `${SHARED_MODULE_SOURCE}\nreturn __curioSharedDuckdbModule;`)(
            fetchImpl, url, FakeBlob,
        ) as (url: string) => Promise<string>;
        return { shared, made };
    }

    const MODULE = "https://curio.example.org/duckdb-eh.wasm";

    it("asks the network once, however many databases start at once", async () => {
        const fetchMock = jest.fn().mockResolvedValue({ ok: true, status: 200, blob: async () => "bytes" });
        const { shared, made } = sharedModule(fetchMock);

        const urls = await Promise.all([1, 2, 3].map(() => shared(MODULE)));

        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(urls).toEqual(["blob:module-1", "blob:module-1", "blob:module-1"]);
        expect(made).toEqual(["application/wasm"]);
    });

    it("asks again after a download that failed", async () => {
        const fetchMock = jest.fn()
            .mockResolvedValueOnce({ ok: false, status: 502, blob: async () => "" })
            .mockResolvedValueOnce({ ok: true, status: 200, blob: async () => "bytes" });
        const { shared } = sharedModule(fetchMock);

        await expect(shared(MODULE)).rejects.toThrow(/answered 502/);
        await Promise.resolve();

        await expect(shared(MODULE)).resolves.toBe("blob:module-1");
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
});
