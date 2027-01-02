/**
 * Whether a typed search finds a row, run on the cases in
 * contracts/textMatch.cases.json through the page's rule
 * (contracts/textMatch.ts). backend/tests/test_discovery/test_text_match.py
 * runs the same file through the server's (app/common/text_match.py), so a
 * search the page answers by itself finds what the same words find in a
 * search the server answers. On main the page looked for the whole search as
 * one phrase in one of a row's texts.
 */
import fs from "fs";
import path from "path";

type SearchCase = { name: string; query: string; texts: (string | null)[]; found: boolean };

const CASES: SearchCase[] = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../../contracts/textMatch.cases.json"), "utf8"),
).cases;

/** Loaded when a test runs, so a checkout without it fails each test on its own. */
const rule = () =>
  require("../../contracts/textMatch") as {
    matchesWords: (query: string, ...texts: (string | null | undefined)[]) => boolean;
  };

test("the cases hold searches that find a row and searches that do not", () => {
  expect(CASES.some((c) => c.found)).toBe(true);
  expect(CASES.some((c) => !c.found)).toBe(true);
});

test.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
  expect(rule().matchesWords(c.query, ...c.texts)).toBe(c.found);
});
