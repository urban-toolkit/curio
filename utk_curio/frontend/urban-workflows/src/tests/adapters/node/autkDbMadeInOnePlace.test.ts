/**
 * The page makes its autk-db databases in one place, autkDbClose's
 * `newAutkDb`, which keeps at most four in use at once: each holds a DuckDB-Wasm
 * worker, and a page that kept one per map ran out of memory in Firefox (the
 * Lower Manhattan park shade dataflow's 10 maps). A database made anywhere
 * else is one the page does not count, so no other module of the page's code
 * makes one: no `new` of `AutkDb`, under its own name or another an import
 * gives it.
 *
 * The code is read as TypeScript reads it, so a string, a template's text and
 * a comment make none: autkDataCompile.ts writes the code of a data section's
 * load, which makes its own database in the sandbox's Node, not on the page,
 * as a template's text.
 */
import fs from 'fs';
import path from 'path';
import ts from 'typescript';

const SRC = path.resolve(__dirname, '../../..');
const MAKER = 'adapters/node/autkDbClose.ts';
const SANDBOX_CODE = 'adapters/node/autkDataCompile.ts';

const relative = (file: string) => path.relative(SRC, file).split(path.sep).join('/');

/** Every file of the page's code under src/, the tests, the Jest mocks and type declarations left out. */
function pageFiles(dir: string = SRC): string[] {
  const files: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (full !== path.join(SRC, 'tests') && entry.name !== 'jestMocks') files.push(...pageFiles(full));
    } else if (/\.[jt]sx?$/.test(entry.name) && !/\.(test|spec)\.[jt]sx?$/.test(entry.name) && !entry.name.endsWith('.d.ts')) {
      files.push(full);
    }
  }
  return files;
}

/** *expression* without the parentheses and the `as` around it. */
function bare(expression: ts.Expression): ts.Expression {
  let at = expression;
  while (ts.isParenthesizedExpression(at) || ts.isAsExpression(at) || ts.isNonNullExpression(at)) at = at.expression;
  return at;
}

/** Whether *expression* reads autk-db's AutkDb: by one of *names*, or off a module (`m.AutkDb`, `m['AutkDb']`). */
function readsAutkDb(expression: ts.Expression, names: ReadonlySet<string>): boolean {
  const at = bare(expression);
  if (ts.isIdentifier(at)) return names.has(at.text);
  if (ts.isPropertyAccessExpression(at)) return at.name.text === 'AutkDb';
  if (ts.isElementAccessExpression(at)) {
    return ts.isStringLiteralLike(at.argumentExpression) && at.argumentExpression.text === 'AutkDb';
  }
  return false;
}

/**
 * How many times *text*, the code of *file*, makes an autk-db database: each
 * `new` of `AutkDb`, with or without its parentheses, of a name the file gives
 * it (`import { AutkDb as Db }`, `const { AutkDb: Db } = ...`,
 * `const Db = m.AutkDb`), or of `AutkDb` read off a module.
 */
function madeIn(file: string, text: string): number {
  // Every form above writes AutkDb somewhere in the code.
  if (!text.includes('AutkDb')) return 0;
  const kind = file.endsWith('.tsx') ? ts.ScriptKind.TSX
    : file.endsWith('.jsx') ? ts.ScriptKind.JSX
      : file.endsWith('.js') ? ts.ScriptKind.JS
        : ts.ScriptKind.TS;
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
  // The names the file gives AutkDb, followed through each name given again.
  const names = new Set<string>(['AutkDb']);
  let grew = true;
  const collect = (node: ts.Node): void => {
    const add = (name: string) => {
      if (!names.has(name)) {
        names.add(name);
        grew = true;
      }
    };
    if (ts.isImportSpecifier(node) && (node.propertyName ?? node.name).text === 'AutkDb') add(node.name.text);
    if (ts.isBindingElement(node) && ts.isIdentifier(node.name) && node.propertyName
      && (ts.isIdentifier(node.propertyName) || ts.isStringLiteralLike(node.propertyName))
      && node.propertyName.text === 'AutkDb') add(node.name.text);
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer
      && readsAutkDb(node.initializer, names)) add(node.name.text);
    ts.forEachChild(node, collect);
  };
  while (grew) {
    grew = false;
    collect(source);
  }
  let made = 0;
  const visit = (node: ts.Node): void => {
    if (ts.isNewExpression(node) && readsAutkDb(node.expression, names)) made += 1;
    ts.forEachChild(node, visit);
  };
  visit(source);
  return made;
}

/** The files of *files*, each its path from src/ and its text, that make an autk-db database of their own. */
function makers(files: Array<[string, string]>): string[] {
  return files.filter(([file, text]) => file !== MAKER && madeIn(file, text) > 0).map(([file]) => file);
}

describe('the page makes its autk-db databases in one place', () => {
  const files = pageFiles();

  test("reads the page's code, the one place among it", () => {
    // A guard on the guard: if the walk stopped short, the rule below would pass.
    expect(files.length).toBeGreaterThan(300);
    expect(files.map(relative)).toEqual(expect.arrayContaining([
      MAKER,
      SANDBOX_CODE,
      'adapters/node/autkComputeDatabase.ts',
      'adapters/node/autkLayerMaterialize.ts',
      'adapters/node/autkGrammarBehavior.tsx',
    ]));
    expect(madeIn(MAKER, fs.readFileSync(path.join(SRC, MAKER), 'utf8'))).toBeGreaterThan(0);
    // The load code autkDataCompile.ts writes names AutkDb and makes one, as text.
    const sandboxCode = fs.readFileSync(path.join(SRC, SANDBOX_CODE), 'utf8');
    expect(sandboxCode).toMatch(/new AutkDb\(\)/);
    expect(madeIn(SANDBOX_CODE, sandboxCode)).toBe(0);
  });

  test('guard: finds a database made anywhere else, under any name, and none in words or text', () => {
    expect(makers([
      ['adapters/node/elsewhere.ts', "const { AutkDb } = await import('@urban-toolkit/autk-db');\nconst db: any = new AutkDb();"],
      ['utils/other.ts', 'const db = new autkDb.AutkDb ();'],
      ['utils/bare.ts', "import { AutkDb } from '@urban-toolkit/autk-db';\nconst db = new AutkDb;"],
      ['utils/renamed.ts', "import { AutkDb as Db } from '@urban-toolkit/autk-db';\nconst db = new Db();"],
      ['utils/destructured.ts', "const { AutkDb: Made } = await import('@urban-toolkit/autk-db');\nconst db = new (Made)();"],
      ['utils/indexed.ts', "const autkDb = await import('@urban-toolkit/autk-db');\nconst db = new autkDb['AutkDb']();"],
      ['utils/aliased.ts', "const autkDb = await import('@urban-toolkit/autk-db');\nconst Db = autkDb.AutkDb;\nconst db = new Db();"],
      ['utils/words.ts', '// Made by newAutkDb, which asks the page for a place, never by new AutkDb() here.'],
      ['utils/text.ts', "const code = `const db = new AutkDb();`;\nconst said = 'new AutkDb()';"],
      ['utils/another.ts', 'class AutkDbView {}\nconst view = new AutkDbView();'],
      [MAKER, 'db = new AutkDb();'],
      // The sandbox's load code as a template's text makes none, and the
      // file is read as any other: a database its own code made is found.
      [SANDBOX_CODE, 'export const load = () => `import { AutkDb } from "@urban-toolkit/autk-db";\nconst db = new AutkDb();`;'],
      [SANDBOX_CODE, "import { AutkDb } from '@urban-toolkit/autk-db';\nexport const load = () => `const db = new AutkDb();`;\nconst db = new AutkDb();"],
    ])).toEqual([
      'adapters/node/elsewhere.ts',
      'utils/other.ts',
      'utils/bare.ts',
      'utils/renamed.ts',
      'utils/destructured.ts',
      'utils/indexed.ts',
      'utils/aliased.ts',
      SANDBOX_CODE,
    ]);
  });

  test('no module of the page but autkDbClose makes one', () => {
    const read = (file: string): [string, string] => [relative(file), fs.readFileSync(file, 'utf8')];
    expect(makers(files.map(read))).toEqual([]);
  });
});
