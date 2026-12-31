/**
 * Write the page that loads the app, `dist/index.html`, from src/index.html.
 *
 * Into the template's head go the `<base>` every other address on the page is
 * relative to, which the page server points at the app's path
 * (cli/static_server.py), the page's icon, written beside the page, and the
 * main script's files, whose names change with what they hold.
 */

const fs = require("fs");
const path = require("path");

const PLUGIN = "IndexPage";
const FILE = "index.html";

class IndexPage {
  constructor({ template, favicon }) {
    this.template = template;
    this.favicon = favicon;
  }

  apply(compiler) {
    const { Compilation, sources } = compiler.webpack;
    const template = path.resolve(compiler.context, this.template);
    const favicon = path.resolve(compiler.context, this.favicon);
    const icon = path.basename(favicon);
    compiler.hooks.thisCompilation.tap(PLUGIN, (compilation) => {
      compilation.hooks.processAssets.tap(
        // Once every file has its last name, the hash of its content included.
        { name: PLUGIN, stage: Compilation.PROCESS_ASSETS_STAGE_REPORT },
        () => {
          // The dev server builds again when either changes.
          compilation.fileDependencies.addAll([template, favicon]);
          // Among the files of a dev server's build are its hot updates, which
          // an open page asks for by itself.
          const scripts = compilation.entrypoints
            .get("main")
            .getFiles()
            .filter((file) => file.endsWith(".js") && !compilation.getAsset(file).info.hotModuleReplacement);
          const tags = [
            '<base href="/">',
            `<link rel="icon" href="${icon}">`,
            ...scripts.map((file) => `<script defer="defer" src="${file}"></script>`),
          ].join("");
          const page = fs.readFileSync(template, "utf8").replace("</head>", () => `${tags}</head>`);
          compilation.emitAsset(icon, new sources.RawSource(fs.readFileSync(favicon)));
          compilation.emitAsset(FILE, new sources.RawSource(page));
        },
      );
    });
  }
}

module.exports = IndexPage;
