/**
 * @jest-environment node
 */
/**
 * The scripts of a page have limits, which CI checks: 0.82 MB for the main
 * script, which every page loads whole, and 6.2 MB for the canvas's part, where
 * most of Curio's code goes. So each grows past them only when somebody raises
 * the limit. The check is scripts/check-script-sizes.cjs, which the Docker
 * image's build runs on the dist/ it just built. It must stay out of `npm run
 * build`: a clone runs that when Curio starts, and stops when it fails
 * (utk_curio/cli/frontend_build.py).
 *
 * The files' names come from the build, since each holds a hash of its content
 * and a part is several files: index.html names the main script's, and
 * page-files.json the canvas's.
 */
import { spawnSync } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

const FRONTEND = path.resolve(__dirname, "../../..");
const CHECK = "scripts/check-script-sizes.cjs";
const MAIN_LIMIT = 820_000;
const CANVAS_LIMIT = 6_200_000;

let dist = "";
beforeEach(() => {
  dist = fs.mkdtempSync(path.join(os.tmpdir(), "curio-dist-"));
});
afterEach(() => {
  fs.rmSync(dist, { recursive: true, force: true });
});

const RUNTIME = "runtime.0123456789abcdef0123.js";
const MAIN = "main.123456789abcdef01234.js";
const CANVAS = "canvas.23456789abcdef012345.js";
const SHARED = "4108.3456789abcdef0123456.js";

/** A dist/ as the build writes one: files of the sizes given, the page that
 *  names the main ones, and the list of the canvas's. */
function build(sizes: Record<string, number>, { page = [RUNTIME, MAIN], canvas = [RUNTIME, SHARED, CANVAS] } = {}) {
  for (const [name, size] of Object.entries(sizes)) {
    fs.writeFileSync(path.join(dist, name), "");
    fs.truncateSync(path.join(dist, name), size);
  }
  const tags = page.map((name) => `<script defer="defer" src="${name}"></script>`).join("");
  fs.writeFileSync(path.join(dist, "index.html"), `<html><head><base href="/">${tags}</head></html>`);
  fs.writeFileSync(path.join(dist, "page-files.json"), JSON.stringify({ main: page, canvas }));
}

function checked() {
  const { status, stdout, stderr } = spawnSync(process.execPath, [path.join(FRONTEND, CHECK), dist], { encoding: "utf8" });
  return { status, said: `${stdout}${stderr}`.trim() };
}

const WITHIN = { [RUNTIME]: 5_000, [MAIN]: MAIN_LIMIT - 5_000, [SHARED]: 1_000_000, [CANVAS]: CANVAS_LIMIT - 1_000_000 };

describe("the limits", () => {
  it("let scripts of their own size through, and say how large each is", () => {
    build(WITHIN);
    expect(checked()).toEqual({
      status: 0,
      said:
        "The main script is 0.82 MB, within its limit of 0.82 MB.\n" +
        "The canvas's part is 6.20 MB, within its limit of 6.20 MB.",
    });
  });

  it("fail on one byte more in any script the page names, saying the size, the limit and what to do", () => {
    build({ ...WITHIN, [RUNTIME]: 5_001 });
    const { status, said } = checked();
    expect(status).toBe(1);
    expect(said).toContain("The main script is 0.82 MB, over its limit of 0.82 MB");
    expect(said).toContain("import()");
    expect(said).toContain("MAIN_LIMIT in check-script-sizes.cjs");
  });

  it("fail on one byte more in any file of the canvas's part", () => {
    build({ ...WITHIN, [SHARED]: 1_000_001 });
    const { status, said } = checked();
    expect(status).toBe(1);
    expect(said).toContain("The canvas's part is 6.20 MB, over its limit of 6.20 MB");
    expect(said).toContain("CANVAS_LIMIT in check-script-sizes.cjs");
  });

  it("fail on the one script every page loaded before it was split", () => {
    build({ [MAIN]: 6_691_000, [CANVAS]: 1 }, { page: [MAIN], canvas: [CANVAS] });
    const { status, said } = checked();
    expect(status).toBe(1);
    expect(said).toContain("The main script is 6.69 MB, over its limit of 0.82 MB");
  });

  it("count a file the page has already once, as the main script's", () => {
    build(WITHIN, { canvas: [RUNTIME, MAIN, SHARED, CANVAS] });
    expect(checked().status).toBe(0);
  });
});

describe("what there is to check", () => {
  it("cannot be passed over", () => {
    build(WITHIN, { page: [] });
    expect(checked()).toEqual({ status: 1, said: "index.html names no script to check" });

    build(WITHIN, { canvas: [] });
    expect(checked()).toEqual({ status: 1, said: "page-files.json names no script of the canvas to check" });

    build(WITHIN);
    fs.rmSync(path.join(dist, SHARED));
    expect(checked().status).toBe(1);
    expect(checked().said).toContain(`There is no ${SHARED}`);

    fs.rmSync(path.join(dist, "page-files.json"));
    expect(checked().said).toContain("There is no page-files.json");
  });

  it("is what the build writes: webpack.config.js names each file by its content, and lists each part's", () => {
    const config = require("../../../webpack.config.js");
    expect(config.output.filename).toBe("[name].[contenthash].js");
    expect(config.output.chunkFilename).toBeUndefined();
    expect(config.output.clean).toBe(true);
    expect(config.optimization.runtimeChunk).toBe("single");
    const plugins = config.plugins.map((plugin: object) => plugin.constructor.name);
    expect(plugins).toEqual(expect.arrayContaining(["PageFiles", "IconChunksAsWritten"]));
  });
});

describe("where it runs", () => {
  it("in the image's frontend stage, right after the build", () => {
    const dockerfile = fs.readFileSync(path.resolve(FRONTEND, "../../../docker/Dockerfile"), "utf8");
    const stage = dockerfile.split(/^FROM /m).find((part) => /^\S+ AS frontend_builder$/m.test(part.split("\n")[0]));
    if (!stage) throw new Error("docker/Dockerfile has no frontend_builder stage");
    const steps = stage.split("\n").filter((line) => line.startsWith("RUN "));
    const built = steps.findIndex((step) => step.includes("scripts.build"));
    expect(built).toBeGreaterThan(-1);
    expect(steps[built + 1]).toBe(`RUN node ${CHECK}`);
  });

  it("never in npm run build, which a start of Curio waits for", () => {
    const { scripts } = JSON.parse(fs.readFileSync(path.join(FRONTEND, "package.json"), "utf8"));
    for (const name of ["prebuild", "build", "postbuild", "build:packages", "build:autk-data"]) {
      expect(scripts[name] ?? "").not.toContain("check-script-sizes");
    }
  });
});
