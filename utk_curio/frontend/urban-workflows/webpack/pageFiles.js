/**
 * Write down which scripts each part of the app is made of: `dist/page-files.json`.
 *
 * webpack puts what several parts share in files of their own, named by a
 * number, so a part is several files and no name says whose they are. The list
 * has, for each part src/ names with `webpackChunkName`, the scripts a page
 * loads for it beside the main one's, which are under `main`.
 * scripts/check-script-sizes.cjs adds them up.
 */

const PLUGIN = "PageFiles";
const FILE = "page-files.json";

class PageFiles {
  apply(compiler) {
    const { Compilation, sources } = compiler.webpack;
    compiler.hooks.thisCompilation.tap(PLUGIN, (compilation) => {
      compilation.hooks.processAssets.tap(
        // Once every file has its last name, the hash of its content included.
        { name: PLUGIN, stage: Compilation.PROCESS_ASSETS_STAGE_REPORT },
        () => {
          const parts = {};
          for (const [name, group] of compilation.namedChunkGroups) {
            parts[name] = group.getFiles().filter((file) => file.endsWith(".js"));
          }
          compilation.emitAsset(FILE, new sources.RawSource(`${JSON.stringify(parts, null, 2)}\n`));
        },
      );
    });
  }
}

module.exports = PageFiles;
