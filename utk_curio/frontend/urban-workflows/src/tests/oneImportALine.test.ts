/**
 * Every import of a module starts a line of its own: the second of two on one
 * line compiles, and is overlooked by whoever reads or searches the imports.
 */
import fs from "fs";
import path from "path";

const SRC = path.resolve(__dirname, "..");

test("no module holds two imports on one line", () => {
  const files = (fs.readdirSync(SRC, { recursive: true }) as string[]).filter((file) => /\.tsx?$/.test(file));
  const joined = files.filter((file) => /^import\b[^\n]*;[ \t]*import\b/m.test(fs.readFileSync(path.join(SRC, file), "utf8")));

  // A guard on the guard: a walk that stopped short would find none.
  expect(files.length).toBeGreaterThan(300);
  expect(joined).toEqual([]);
});
