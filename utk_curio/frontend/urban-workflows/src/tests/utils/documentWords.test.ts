/**
 * What an editor says of a wrong word in a document of a package's grammar. Its
 * run says the same (`sandbox/util/documents.py`): documentWords.cases.json
 * holds the cases both sides run (`sandbox/tests/test_documents.py`).
 */
import cases from "../../utils/references/documentWords.cases.json";
import { wordsAt, wrongChoice, wrongName, type Rules } from "../../utils/references/documentWords";

test.each(cases.choices.map((one) => [one.name, one] as const))("a wrong choice: %s", (_name, one) => {
  expect(wrongChoice(one.value, one.choices)).toBe(one.says);
});

test.each(cases.names.map((one) => [one.name, one] as const))("a wrong name: %s", (_name, one) => {
  expect(wrongName(one.word, one.names)).toBe(one.says);
});

test.each(cases.documents.map((one) => [one.name, one] as const))("in a document: %s", (_name, one) => {
  const rules = cases.rules as unknown as Rules;
  expect(wordsAt(rules, one.text, one.text.indexOf(one.at))).toBe("editor" in one ? one.editor : one.says);
});

test("a word that fits, and a mistake of another kind, keep the editor's own words", () => {
  const rules = { properties: { season: { enum: ["spring"] }, rows: { type: "number" } }, additionalProperties: false };
  const text = '{"season": "spring", "rows": "two"}';
  for (const piece of ['"season"', '"spring"', '"rows"', '"two"', "{"]) expect(wordsAt(rules, text, text.indexOf(piece))).toBeNull();
});

test("shapes that share their parts are gone through once each", () => {
  // Three ways to the next level, 30 levels down: 3 to the power of 30 ways to the last one.
  const levels = Array.from({ length: 30 }, (_, n) => {
    const next = { properties: { in: { $ref: `#/$defs/level${n + 1}` } } };
    return [`level${n}`, { anyOf: [{ ...next }, { ...next }, { ...next }] }];
  });
  const rules = { $defs: { ...Object.fromEntries(levels), level30: { properties: { crop: { enum: ["Maize"] } } } }, $ref: "#/$defs/level0" };
  const text = `${'{"in": '.repeat(30)}{"crop": "Maiz"}${"}".repeat(30)}`;
  expect(wordsAt(rules, text, text.indexOf('"Maiz"'))).toBe("'Maiz' is not one of its choices. Did you mean Maize? It takes Maize");
});

test("rules that lead back to themselves end", () => {
  const rules = { $defs: { bed: { properties: { beds: { items: { $ref: "#/$defs/bed" } }, crop: { enum: ["Maize"] } } } }, $ref: "#/$defs/bed" };
  const text = '{"beds": [{"beds": [{"crop": "Maiz"}]}]}';
  expect(wordsAt(rules, text, text.indexOf('"Maiz"'))).toBe("'Maiz' is not one of its choices. Did you mean Maize? It takes Maize");
});
