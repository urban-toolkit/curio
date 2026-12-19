// Exercise a temporary webpack entry that imports the real bus by its regular
// path, just as the native map does. No backend or web requests are needed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createRequire } = require("node:module");
const { compile, freshDirectory } = require("./build.cjs");

async function run() {
  if (!process.argv[2]) throw new Error("Usage: node test.cjs FRONTEND");
  const frontend = fs.realpathSync(process.argv[2]);
  const { JSDOM } = createRequire(path.join(frontend, "package.json"))("jsdom");
  const work = fs.mkdtempSync(path.join(os.tmpdir(), "stewards-map-test-"));
  process.chdir(frontend);
  try {
    assert.throws(() => freshDirectory(frontend, frontend), /outside/);
    const output = freshDirectory(frontend, path.join(work, "dist"));
    assert.throws(() => freshDirectory(frontend, output), /EEXIST/);
    await compile(frontend, output, config => {
      config.entry[1] = "./src/utils/editFeatures/mapEditBus.ts";
      config.output.library = { type: "window", name: "testNativeBus" };
      config.output.publicPath = "/";
    });
    const js = fs.readFileSync(path.join(output, "bundle.js"), "utf8");
    function open(url, backend, existing) {
      const { window } = new JSDOM("", { url, runScripts: "outside-only" });
      if (backend) window.__CURIO_BACKEND_URL__ = backend;
      if (existing) window.curioRecifeLiveMap = existing;
      window.eval(js);
      return window;
    }
    for (const page of ["http://127.0.0.1:8090", "http://localhost", "https://[::1]"]) {
      const window = open(page, "http://127.0.0.1:5002");
      const api = window.curioRecifeLiveMap;
      assert.deepEqual(Object.keys(api).sort(), ["editMap", "editMapLayerId", "onMapSession", "toMercator"]);
      assert(Object.isFrozen(api));
      assert.equal(Object.getOwnPropertyDescriptor(window, "curioRecifeLiveMap").writable, false);
      let changes = 0;
      const stop = api.onMapSession("map", () => changes++);
      const map = {};
      window.testNativeBus.registerEditMap("other", {});
      assert.equal(api.editMap("map"), undefined);
      window.testNativeBus.registerEditMap("map", map, table => table.toUpperCase());
      assert.equal(api.editMap("map"), map);
      assert.equal(api.editMapLayerId("map", "layer"), "LAYER");
      assert.equal(api.toMercator, window.testNativeBus.toMercator);
      assert.equal(changes, 1);
      stop();
      window.testNativeBus.registerEditMap("map", null);
      assert.equal(changes, 1);
      assert.equal(api.editMap("map"), undefined);
      window.close();
    }
    for (const [url, backend] of [
      ["https://localhost.example.org"],
      ["https://example.org"],
      ["file:///index.html"],
      ["http://127.0.0.1", "https://example.org"],
    ]) {
      const window = open(url, backend);
      assert.equal(window.curioRecifeLiveMap, undefined);
      window.close();
    }
    const existing = {};
    const window = open("http://localhost", undefined, existing);
    assert.equal(window.curioRecifeLiveMap, existing);
    window.close();
    console.log("Local map bridge passed registry, lifecycle, origin and output checks.");
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
