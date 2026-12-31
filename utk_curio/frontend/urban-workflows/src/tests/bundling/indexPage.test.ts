/**
 * @jest-environment node
 */
/**
 * dist/index.html, the page that loads the app, which webpack/indexPage.js
 * writes from src/index.html. The page server points its `<base>` at the app's
 * path (utk_curio/cli/static_server.py), so the tag has to come before every
 * address on the page, and each address has to be relative.
 *
 * These build a small app with the page Curio has, its template and its icon.
 * CI serves the built page alone, so what a dev server's build does to the page
 * is checked here only.
 */
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

const FRONTEND = path.resolve(__dirname, "../../..");
const TEMPLATE = path.join(FRONTEND, "src/index.html");
const FAVICON = path.join(FRONTEND, "src/assets/favicon.ico");

const webpack = require("webpack");
const IndexPage = require("../../../webpack/indexPage.js");

// The first build loads most of webpack, some 540 files, which can outlast a
// case's 5 s.
jest.setTimeout(15000);

let root = "";
let compiler: any = null;
beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "curio-index-page-"));
});
afterEach(async () => {
  if (compiler) await new Promise((closed) => compiler.close(closed));
  compiler = null;
  fs.rmSync(root, { recursive: true, force: true });
});

const dist = (name = "") => path.join(root, "dist", name);
const page = () => fs.readFileSync(dist("index.html"), "utf8");
const built = () => fs.readdirSync(dist()).sort();
/** The scripts the page names, in its order. */
const scripts = () => Array.from(page().matchAll(/<script\b[^>]*\ssrc="([^"]+)"/g), (tag) => tag[1]);

/** The app's entry point, which says *what*. */
function write(what: string) {
  fs.writeFileSync(path.join(root, "index.js"), `document.title = ${JSON.stringify(what)};\n`);
}

/** Curio's own output and runtime settings on the small app, with *more*. */
function app(more: { mode: string; plugins?: object[]; output?: object }) {
  compiler = webpack({
    mode: more.mode,
    context: root,
    entry: "./index.js",
    cache: false,
    devtool: false,
    output: { filename: "[name].[contenthash].js", path: dist(), clean: true, publicPath: "auto", ...more.output },
    optimization: { runtimeChunk: "single", minimize: false },
    // What a dev server keeps from one build to the next: a hot update is what
    // changed since.
    recordsPath: path.join(root, "records.json"),
    plugins: [new IndexPage({ template: TEMPLATE, favicon: FAVICON }), ...(more.plugins ?? [])],
  });
}

function build(): Promise<any> {
  return new Promise((resolve, reject) => {
    compiler.run((error: Error | null, stats: any) => {
      if (error || stats.hasErrors()) reject(error ?? new Error(stats.toString("errors-only")));
      else resolve(stats.compilation);
    });
  });
}

describe("the page that loads the app", () => {
  it("is the template, with the base, the icon and the main script's files at the end of its head", async () => {
    write("Curio");
    app({ mode: "production" });
    await build();

    const [runtime, main] = scripts();
    expect(runtime).toMatch(/^runtime\.[0-9a-f]{20}\.js$/);
    expect(main).toMatch(/^main\.[0-9a-f]{20}\.js$/);
    expect(page()).toBe(
      fs.readFileSync(TEMPLATE, "utf8").replace(
        "</head>",
        '<base href="/"><link rel="icon" href="favicon.ico">' +
          `<script defer="defer" src="${runtime}"></script><script defer="defer" src="${main}"></script></head>`,
      ),
    );
    expect(built()).toEqual(["favicon.ico", "index.html", main, runtime].sort());
    expect(fs.readFileSync(dist("favicon.ico")).equals(fs.readFileSync(FAVICON))).toBe(true);
  });

  it("names the files of the last build, once an edit has renamed one", async () => {
    write("before");
    app({ mode: "production" });
    await build();
    const before = scripts();

    write("after");
    await build();
    const after = scripts();
    expect(after).toHaveLength(2);
    expect(after[1]).not.toBe(before[1]);
    expect(built()).toEqual(["favicon.ico", "index.html", ...after].sort());
  });
});

describe("the page of a dev server", () => {
  it("names no hot update, which an open page asks for by itself", async () => {
    write("before");
    app({
      mode: "development",
      output: { filename: "[name].js", clean: false },
      plugins: [new webpack.HotModuleReplacementPlugin()],
    });
    await build();
    expect(scripts()).toEqual(["runtime.js", "main.js"]);

    write("after");
    const { entrypoints } = await build();
    // A guard on the guard: with no hot update among them there is nothing to leave out.
    expect(entrypoints.get("main").getFiles()).toContainEqual(expect.stringMatching(/^main\..*\.hot-update\.js$/));
    expect(scripts()).toEqual(["runtime.js", "main.js"]);
  });

  it("is built again when the template or the icon changes", async () => {
    write("Curio");
    app({ mode: "development" });
    const { fileDependencies } = await build();
    expect([TEMPLATE, FAVICON].filter((file) => !fileDependencies.has(file))).toEqual([]);
  });
});

describe("the app's build", () => {
  it("writes its page this way", () => {
    const { plugins } = require("../../../webpack.config.js");
    const [indexPage, ...others] = plugins.filter((plugin: object) => plugin.constructor.name === "IndexPage");
    expect(others).toEqual([]);
    expect(path.resolve(FRONTEND, indexPage.template)).toBe(TEMPLATE);
    expect(path.resolve(FRONTEND, indexPage.favicon)).toBe(FAVICON);
  });
});
