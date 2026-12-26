/**
 * @jest-environment node
 */
/**
 * The page's main script has a limit, 7.5 MB, which CI checks: every page loads
 * that script whole, so it grows only when somebody raises the limit. The check
 * is scripts/check-main-script-size.cjs, which the Docker image's build runs on
 * the dist/ it just built. It must stay out of `npm run build`: a clone runs
 * that when Curio starts, and stops when it fails
 * (utk_curio/cli/frontend_build.py).
 */
import { spawnSync } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

const FRONTEND = path.resolve(__dirname, "../../..");
const CHECK = "scripts/check-main-script-size.cjs";
const LIMIT = 7_500_000;

let dist = "";
beforeEach(() => {
  dist = fs.mkdtempSync(path.join(os.tmpdir(), "curio-dist-"));
});
afterEach(() => {
  fs.rmSync(dist, { recursive: true, force: true });
});

/** The check's outcome on a dist/ whose main script has *size* bytes, or that has none. */
function checked(size: number | null) {
  if (size !== null) {
    const script = path.join(dist, "bundle.js");
    fs.writeFileSync(script, "");
    fs.truncateSync(script, size);
  }
  const { status, stdout, stderr } = spawnSync(process.execPath, [path.join(FRONTEND, CHECK), dist], { encoding: "utf8" });
  return { status, said: `${stdout}${stderr}`.trim() };
}

describe("the main script's limit", () => {
  it("lets a script of the limit's own size through, and says how large it is", () => {
    expect(checked(LIMIT)).toEqual({ status: 0, said: "bundle.js is 7.50 MB, within its limit of 7.50 MB." });
  });

  it("fails on one byte more, naming the size, the limit and what to do", () => {
    const { status, said } = checked(LIMIT + 1);
    expect(status).toBe(1);
    expect(said).toContain("bundle.js, is 7.50 MB, over its limit of 7.50 MB");
    expect(said).toContain("import()");
  });

  it("fails on the script this check was made for", () => {
    const { status, said } = checked(12_711_000);
    expect(status).toBe(1);
    expect(said).toContain("bundle.js, is 12.71 MB, over its limit of 7.50 MB");
  });

  it("fails when there is no main script, so a renamed one is not passed over", () => {
    const { status, said } = checked(null);
    expect(status).toBe(1);
    expect(said).toContain("no main script to check");
  });
});

describe("where it runs", () => {
  it("in the image's frontend stage, right after the build", () => {
    const dockerfile = fs.readFileSync(path.resolve(FRONTEND, "../../../docker/Dockerfile"), "utf8");
    const stage = dockerfile.split(/^FROM /m).find((part) => /^\S+ AS frontend_builder$/m.test(part.split("\n")[0]));
    if (!stage) throw new Error("docker/Dockerfile has no frontend_builder stage");
    const steps = stage.split("\n").filter((line) => line.startsWith("RUN "));
    const build = steps.findIndex((step) => step.includes("scripts.build"));
    expect(build).toBeGreaterThan(-1);
    expect(steps[build + 1]).toBe(`RUN node ${CHECK}`);
  });

  it("never in npm run build, which a start of Curio waits for", () => {
    const { scripts } = JSON.parse(fs.readFileSync(path.join(FRONTEND, "package.json"), "utf8"));
    for (const name of ["prebuild", "build", "postbuild", "build:packages", "build:autk-data"]) {
      expect(scripts[name] ?? "").not.toContain("check-main-script-size");
    }
  });
});
