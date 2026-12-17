/**
 * The page makes its autk-db databases in one place, autkDbClose's
 * `newAutkDb`, which keeps at most four alive at once: each holds a DuckDB-Wasm
 * worker, and a page that kept one per map ran out of memory in Firefox (the
 * Lower Manhattan park shade dataflow's 10 maps). A database made anywhere
 * else is one the page does not count, so no other module of the page's code
 * writes `new AutkDb(`.
 *
 * autkDataCompile.ts writes the code of a data section's load, which makes
 * its own database in the sandbox's Node, not on the page: it is left out by
 * name.
 */
import fs from 'fs';
import path from 'path';

const SRC = path.resolve(__dirname, '../../..');
const MAKER = 'adapters/node/autkDbClose.ts';
const SANDBOX_CODE = 'adapters/node/autkDataCompile.ts';
/** `new AutkDb(`, or `new <module>.AutkDb(`. */
const MAKES = /\bnew\s+(?:[\w$]+\.)*AutkDb\s*\(/;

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

/** The files of *files*, each its path from src/ and its text, that make an autk-db database of their own. */
function makers(files: Array<[string, string]>): string[] {
  return files.filter(([file, text]) => file !== MAKER && file !== SANDBOX_CODE && MAKES.test(text)).map(([file]) => file);
}

describe('the page makes its autk-db databases in one place', () => {
  const files = pageFiles();

  test("reads the page's code, the one place among it", () => {
    // A guard on the guard: if the walk stopped short, the rule below would pass.
    expect(files.length).toBeGreaterThan(300);
    expect(files.map(relative)).toEqual(expect.arrayContaining([
      MAKER,
      'adapters/node/autkComputeDatabase.ts',
      'adapters/node/autkLayerMaterialize.ts',
      'adapters/node/autkGrammarBehavior.tsx',
    ]));
    expect(MAKES.test(fs.readFileSync(path.join(SRC, MAKER), 'utf8'))).toBe(true);
  });

  test('guard: finds a database made anywhere else, and none named in a word', () => {
    expect(makers([
      ['adapters/node/elsewhere.ts', "const { AutkDb } = await import('@urban-toolkit/autk-db');\nconst db: any = new AutkDb();"],
      ['utils/other.ts', 'const db = new autkDb.AutkDb ();'],
      ['utils/words.ts', '// Made by newAutkDb, which asks the page for a place.'],
      [MAKER, 'db = new AutkDb();'],
      [SANDBOX_CODE, 'const db = new AutkDb();'],
    ])).toEqual(['adapters/node/elsewhere.ts', 'utils/other.ts']);
  });

  test('no module of the page but autkDbClose makes one', () => {
    const read = (file: string): [string, string] => [relative(file), fs.readFileSync(file, 'utf8')];
    expect(makers(files.map(read))).toEqual([]);
  });
});
