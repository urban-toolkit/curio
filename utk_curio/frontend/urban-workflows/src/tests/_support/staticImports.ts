/**
 * What a file's static imports reach, followed from file to file: all of it is
 * in the script webpack makes of that file, whatever a page then shows. A
 * `require("...")` counts as one, wherever it stands, since webpack bundles it
 * too. What is asked for with `import()` is not followed: webpack puts it in a
 * file of its own.
 *
 * Babel says what each file imports, as it does in the build: it drops an
 * import used only as a type, written with the word `type` or not.
 */
import * as fs from "fs";
import * as path from "path";
import { transformSync, traverse, types as t } from "@babel/core";

/** The modules *text*, the source of *file*, imports, requires or exports from, as written. */
export function importsOf(file: string, text: string): string[] {
  const made = transformSync(text, {
    filename: file,
    babelrc: false,
    configFile: false,
    ast: true,
    code: false,
    presets: [require("@babel/preset-typescript")],
  });
  if (!made?.ast) throw new Error(`Babel read nothing of ${file}`);
  const modules: string[] = [];
  const from = ({ node }: { node: { source?: t.StringLiteral | null } }) => {
    if (node.source) modules.push(node.source.value);
  };
  traverse(made.ast, {
    ImportDeclaration: from,
    ExportNamedDeclaration: from,
    ExportAllDeclaration: from,
    CallExpression({ node }) {
      const [asked] = node.arguments;
      if (t.isIdentifier(node.callee, { name: "require" }) && t.isStringLiteral(asked)) modules.push(asked.value);
    },
  });
  return modules;
}

const ENDINGS = ["", ".tsx", ".ts", ".js", "/index.tsx", "/index.ts", "/index.js"];

/** The app's file *spec* names in *file*, or null for a package: relative, or from *src*, as webpack.config.js resolves one. */
function appFile(spec: string, file: string, src: string): string | null {
  const at = spec.startsWith(".") ? path.resolve(path.dirname(file), spec) : path.join(src, spec);
  for (const ending of ENDINGS) {
    if (fs.existsSync(at + ending) && fs.statSync(at + ending).isFile()) return at + ending;
  }
  if (spec.startsWith(".")) throw new Error(`${file} imports ${spec}, which is no file`);
  return null;
}

export interface Reached {
  /** The app's own files, relative to *src*. */
  files: Set<string>;
  /** Each package's module, as imported, with the shortest chain of files that leads to it. */
  packages: Map<string, string[]>;
}

/** Everything the static imports of *entry*, a file under *src*, reach. */
export function staticImportsFrom(entry: string, src: string): Reached {
  const relative = (file: string) => path.relative(src, file).split(path.sep).join("/");
  const reached: Reached = { files: new Set([relative(entry)]), packages: new Map() };
  const waiting: Array<{ file: string; chain: string[] }> = [{ file: entry, chain: [relative(entry)] }];
  for (let next = waiting.shift(); next; next = waiting.shift()) {
    const { file, chain } = next;
    for (const spec of importsOf(file, fs.readFileSync(file, "utf8"))) {
      const found = appFile(spec, file, src);
      if (!found) {
        if (!reached.packages.has(spec)) reached.packages.set(spec, [...chain, spec]);
      } else if (!reached.files.has(relative(found))) {
        reached.files.add(relative(found));
        if (/\.[jt]sx?$/.test(found)) waiting.push({ file: found, chain: [...chain, relative(found)] });
      }
    }
  }
  return reached;
}
