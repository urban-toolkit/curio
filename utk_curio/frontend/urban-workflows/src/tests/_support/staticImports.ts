/**
 * What a file's static imports reach, followed from file to file: all of it is
 * in the script webpack makes of that file, whatever a page then shows. A
 * `require("...")` counts as one, wherever it stands, since webpack bundles it
 * too. What is asked for with `import()` is not followed: webpack puts it in a
 * part of its own, which `partsAskedBy` follows from its file on.
 *
 * Babel says what each file imports, as it does in the build: it drops an
 * import used only as a type, written with the word `type` or not.
 */
import * as fs from "fs";
import * as path from "path";
import { transformSync, traverse, types as t } from "@babel/core";

interface Imports {
  /** Imported, required or exported from. */
  now: string[];
  /** Asked for with `import()`. */
  later: string[];
}

function read(file: string, text: string): Imports {
  const made = transformSync(text, {
    filename: file,
    babelrc: false,
    configFile: false,
    ast: true,
    code: false,
    presets: [require("@babel/preset-typescript")],
  });
  if (!made?.ast) throw new Error(`Babel read nothing of ${file}`);
  const found: Imports = { now: [], later: [] };
  const from = ({ node }: { node: { source?: t.StringLiteral | null } }) => {
    if (node.source) found.now.push(node.source.value);
  };
  traverse(made.ast, {
    ImportDeclaration: from,
    ExportNamedDeclaration: from,
    ExportAllDeclaration: from,
    CallExpression({ node }) {
      const [asked] = node.arguments;
      if (!t.isStringLiteral(asked)) return;
      if (t.isIdentifier(node.callee, { name: "require" })) found.now.push(asked.value);
      if (t.isImport(node.callee)) found.later.push(asked.value);
    },
  });
  return found;
}

/** The modules *text*, the source of *file*, imports, requires or exports from, as written. */
export const importsOf = (file: string, text: string): string[] => read(file, text).now;

/** The modules *text*, the source of *file*, asks for with `import()`, as written. */
export const importedLater = (file: string, text: string): string[] => read(file, text).later;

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

const under = (src: string, file: string) => path.relative(src, file).split(path.sep).join("/");

export interface Reached {
  /** The app's own files, relative to *src*. */
  files: Set<string>;
  /** Each package's module, as imported, with the shortest chain of files that leads to it. */
  packages: Map<string, string[]>;
}

/** Everything the static imports of *entry*, a file under *src*, reach. */
export function staticImportsFrom(entry: string, src: string): Reached {
  const reached: Reached = { files: new Set([under(src, entry)]), packages: new Map() };
  const waiting: Array<{ file: string; chain: string[] }> = [{ file: entry, chain: [under(src, entry)] }];
  for (let next = waiting.shift(); next; next = waiting.shift()) {
    const { file, chain } = next;
    for (const spec of importsOf(file, fs.readFileSync(file, "utf8"))) {
      const found = appFile(spec, file, src);
      if (!found) {
        if (!reached.packages.has(spec)) reached.packages.set(spec, [...chain, spec]);
      } else if (!reached.files.has(under(src, found))) {
        reached.files.add(under(src, found));
        if (/\.[jt]sx?$/.test(found)) waiting.push({ file: found, chain: [...chain, under(src, found)] });
      }
    }
  }
  return reached;
}

/** Each part *file*, under *src*, asks for with `import()`, by its file, and everything that part's static imports reach. */
export function partsAskedBy(file: string, src: string): Map<string, Reached> {
  const parts = new Map<string, Reached>();
  for (const spec of importedLater(file, fs.readFileSync(file, "utf8"))) {
    const part = appFile(spec, file, src);
    if (!part) throw new Error(`${file} asks for ${spec}, which is no file of the app`);
    parts.set(under(src, part), staticImportsFrom(part, src));
  }
  return parts;
}
