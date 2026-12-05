/**
 * @jest-environment node
 */
/**
 * Monaco's editor sanitizes the HTML of its hovers and suggestions with
 * DOMPurify, from a copy monaco-editor ships of its own: DOMPurify 3.2.7 in
 * monaco-editor 0.55.1, and still 3.4.17 in 0.58.0. Dependabot reads only the
 * lockfile's dompurify, which nothing else imports, so the copy that ran was
 * never checked against DOMPurify's advisories. webpack.config.js sends
 * monaco's import of its copy to the dompurify package instead, whose floor
 * package.json's overrides set.
 *
 * Run against the monaco-editor and dompurify this checkout installs, so a new
 * monaco-editor that moves or renames its copy fails here instead of shipping
 * it again.
 */
import * as fs from "fs";
import { createRequire } from "module";
import * as path from "path";

const FRONTEND = path.join(__dirname, "../../..");
const SANITIZER = path.join(FRONTEND, "node_modules/monaco-editor/esm/vs/base/browser/domSanitize.js");
const DOMPURIFY = path.join(FRONTEND, "node_modules/dompurify");

// The resolver webpack itself loads, found as a require from webpack's own folder finds it.
const { ResolverFactory } = createRequire(path.join(FRONTEND, "node_modules/webpack/package.json"))("enhanced-resolve");
const config = require("../../../webpack.config.js");

/** The first DOMPurify past GHSA-hrxw-jjj6-2g2j and GHSA-qm7q-q8h9-jg8q. */
const FLOOR = [3, 5, 0];

/** What monaco's sanitizer imports DOMPurify from, as its source says. */
function sanitizerImport(): string {
    const source = fs.readFileSync(SANITIZER, "utf8");
    const match = source.match(/^import\s+\w+\s+from\s+['"]([^'"]*purify[^'"]*)['"];?\s*$/m);
    if (!match) throw new Error(`${SANITIZER} no longer has a default import of DOMPurify`);
    return match[1];
}

/**
 * The file webpack bundles for that import: its resolver, on this config's
 * resolve options, from the sanitizer's real folder, as webpack resolves a
 * module's imports from its real path.
 */
function bundledPurify(): string {
    const resolver = ResolverFactory.createResolver({
        fileSystem: fs,
        useSyncFileSystemCalls: true,
        ...config.resolve,
        conditionNames: ["import", "module", "webpack", "browser", "default"],
        mainFields: ["browser", "module", "main"],
    });
    const from = fs.realpathSync(path.dirname(SANITIZER));
    return fs.realpathSync(resolver.resolveSync({}, from, sanitizerImport()));
}

function atLeast(version: string, floor: number[]): boolean {
    const parts = version.split(/[.-]/).slice(0, floor.length).map(Number);
    for (let i = 0; i < floor.length; i++) {
        if (parts[i] !== floor[i]) return parts[i] > floor[i];
    }
    return true;
}

describe("the DOMPurify monaco's editor sanitizes with, as webpack bundles it", () => {
    it("is the dompurify package this checkout installs, not monaco-editor's own copy", () => {
        expect(bundledPurify()).toBe(fs.realpathSync(path.join(DOMPURIFY, "dist/purify.es.mjs")));
    });

    it("is DOMPurify 3.5.0 or later", () => {
        const { version } = JSON.parse(fs.readFileSync(path.join(DOMPURIFY, "package.json"), "utf8"));
        expect(atLeast(version, FLOOR) ? "3.5.0 or later" : version).toBe("3.5.0 or later");
        expect(fs.readFileSync(bundledPurify(), "utf8")).toContain(`@license DOMPurify ${version} `);
    });
});
