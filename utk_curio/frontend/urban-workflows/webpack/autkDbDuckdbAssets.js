/**
 * Serve autk-db's DuckDB worker and wasm from this build again.
 *
 * autk-db chooses DuckDB's files at run time, beside a base URL: the one its
 * `init()` is given, else `import.meta.url`, whose `file:` and http(s) forms
 * pick the files beside autk-db (`new URL("./duckdb-eh.wasm", base)`), so that
 * a Vite app serves them locally and a CDN import falls back to jsDelivr.
 * webpack only emits and rewrites a `new URL("<file>", import.meta.url)`
 * written out literally. Through the base it emits nothing, and it replaces
 * `import.meta.url` itself with the module's `file://` path at build time, so
 * DuckDB's worker was asked to `importScripts` a `file://` URL the browser
 * refuses, and every Autark map and plot hung.
 *
 * This loader writes those URLs out literally again, which is what autk-db 2
 * did: webpack emits the four files as assets served by this instance, the
 * `file:` path webpack leaves picks them, and duckdb's worker still passes
 * through duckdbExtensionMirror.js (#318).
 *
 * The worker starts from a blob that only runs `importScripts`, so it cannot
 * see the page. The loader also puts the backend address the page resolved
 * (`globalThis.__curioBackendUrl`, set by index.tsx) into that blob, which is
 * where duckdbExtensionMirror.js reads it.
 *
 * Every Autark map and plot builds its own DuckDB, and each one's worker
 * fetched DuckDB's 36 MB module itself. Three maps on a dashboard asked for it
 * at once; behind a proxy that compresses it on the fly, so with no length,
 * Chromium hands the three to one cache write, and a cache that cannot hold the
 * module (a private window's, in memory) fails the other two
 * (net::ERR_CACHE_WRITE_FAILURE): two maps never drew. The page now downloads
 * the module once and hands every database the same copy, as a blob URL
 * (SHARED_MODULE_SOURCE); a download that fails is asked again by the next.
 *
 * It fails the build, rather than a map at run time, when autk-db's code no
 * longer has the shape it rewrites.
 */

const REGION = /\/\/#region src\/duckdb-browser\.ts[\s\S]*?\/\/#endregion/;

/** DuckDB's four files, each a module and a worker for the mvp and eh builds. */
const FILES = ["duckdb-mvp.wasm", "duckdb-browser-mvp.worker.js", "duckdb-eh.wasm", "duckdb-browser-eh.worker.js"];

/** One download of each DuckDB module the page's databases instantiate. */
const SHARED_MODULE_SOURCE = `const __curioDuckdbModules = new Map();
function __curioSharedDuckdbModule(url) {
\tlet shared = __curioDuckdbModules.get(url);
\tif (!shared) {
\t\tshared = fetch(url).then((response) => {
\t\t\tif (!response.ok) throw new Error(\`DuckDB's module \${url} answered \${response.status}\`);
\t\t\treturn response.blob();
\t\t}).then((blob) => URL.createObjectURL(new Blob([blob], { type: "application/wasm" })));
\t\t__curioDuckdbModules.set(url, shared);
\t\tshared.catch(() => __curioDuckdbModules.delete(url));
\t}
\treturn shared;
}
`;

function fail(what) {
  throw new Error(
    `autkDbDuckdbAssets: ${what}. autk-db's browser build changed; see webpack/autkDbDuckdbAssets.js`,
  );
}

function rewriteDuckdbAssetUrls(source) {
  const region = source.match(REGION);
  if (!region) fail("no duckdb-browser region");
  // The base webpack leaves, import.meta.url as a file: path, picks the files beside autk-db.
  const beside = region[0].match(/if \((\w+)\.startsWith\("file:"\)\) return (\w+)\(\1\);/);
  if (!beside) fail("a file: import.meta.url no longer picks the files beside autk-db");
  const picker = region[0].match(new RegExp(`function ${beside[2]}\\(\\w+\\) \\{[\\s\\S]*?\\n\\}`));
  if (!picker) fail(`no function ${beside[2]} that names the files beside autk-db`);
  const asset = /new URL\(\s*(?:\/\*[^*]*\*\/\s*)?("\.\/duckdb-[\w.-]+\.(?:wasm|js)"),\s*\w+\s*\)/g;
  const files = new Set();
  const picks = picker[0].replace(asset, (_, file) => {
    files.add(JSON.parse(file).slice(2));
    return `new URL(${file}, import.meta.url)`;
  });
  if (files.size === 0) fail("no DuckDB asset URL to rewrite");
  const missing = FILES.filter((file) => !files.has(file));
  if (missing.length > 0) fail(`no URL of ${missing.join(", ")} to rewrite`);
  let rewritten = region[0].replace(picker[0], picks);
  const blob = /`importScripts\(\$\{JSON\.stringify\((\w+)\.mainWorker\)\}\);`/;
  if (!blob.test(rewritten)) fail("no importScripts blob for DuckDB's worker");
  rewritten = rewritten.replace(
    blob,
    (_, bundle) =>
      "`self.__curioBackendUrl = ${JSON.stringify(String(globalThis.__curioBackendUrl || \"\"))};" +
      `importScripts(\${JSON.stringify(${bundle}.mainWorker)});\``,
  );
  const instantiate = /\.instantiate\((\w+)\.mainModule\)/;
  if (!instantiate.test(rewritten)) fail("no instantiate(bundle.mainModule) to hand the shared module");
  rewritten = rewritten.replace(
    instantiate,
    (_, bundle) => `.instantiate(await __curioSharedDuckdbModule(${bundle}.mainModule))`,
  );
  // After the region's own opening line, so the region still starts as it did.
  rewritten = rewritten.replace(/^(.*\n)/, (line) => line + SHARED_MODULE_SOURCE);
  return source.replace(region[0], rewritten);
}

module.exports = function autkDbDuckdbAssets(source) {
  return rewriteDuckdbAssetUrls(source);
};
module.exports.rewriteDuckdbAssetUrls = rewriteDuckdbAssetUrls;
module.exports.SHARED_MODULE_SOURCE = SHARED_MODULE_SOURCE;
module.exports.FILES = FILES;
