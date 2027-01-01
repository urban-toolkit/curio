/**
 * A document that runs, as the call of its package's function: what the page
 * sends for it. A run on the server writes the call too
 * (`execution/document_call.py`), and a kept result is found by the code of its
 * node, so both write the same text, to the letter: documentCall.cases.json
 * holds the cases both sides run (`tests/test_execution/test_document_call.py`).
 */
import cases from "../../utils/references/documentCall.cases.json";
import type { ReferenceScope } from "../../utils/references/codeReferences";
import { asCall, nodeCode, placeAt } from "../../utils/references/documentCall";

type Call = { name: string; document: string; argument?: string; mistake?: string };
type Run = {
  name: string;
  document: string;
  widgets?: unknown[];
  slots?: number[];
  selections?: unknown[];
  argument?: string;
  problems?: string[];
};

const [module, name] = cases.run.split(":");
const call = (argument: string, checked = true) =>
  `from ${module} import ${name}\n\nreturn ${name}(${checked ? `checked(${argument})` : argument})`;

describe("a document is the argument of the call", () => {
  test.each((cases.calls as Call[]).map((one) => [one.name, one] as const))("%s", (_name, one) => {
    const whole = { code: one.document, mistake: one.mistake };
    expect(asCall(one.document, cases.run)).toEqual(one.mistake ? whole : { code: call(one.argument!), mistake: null });
    // As a notebook gets it, whose kernel has no check of Curio's.
    expect(asCall(one.document, cases.run, false)).toEqual(one.mistake ? whole : { code: call(one.argument!, false), mistake: null });
  });
});

describe("a run writes the chips in as in Python code", () => {
  test.each((cases.runs as Run[]).map((one) => [one.name, one] as const))("%s", (_name, one) => {
    const scope = {
      widgets: one.widgets ?? [],
      inputs: (one.slots ?? []).map((slot) => ({ slot })),
      selections: one.selections ?? [],
    } as unknown as ReferenceScope;
    const { code, problems } = nodeCode(one.document, scope, "document", { run: cases.run });
    expect(problems.map((problem) => problem.message)).toEqual(one.problems ?? []);
    if (one.argument !== undefined) expect(code).toBe(call(one.argument));
  });

  test("any other node's text goes as it did", () => {
    const scope = { widgets: [{ name: "rows", type: "number", default: 3 }], inputs: [] } as unknown as ReferenceScope;
    expect(nodeCode("return [!! rows !!]", scope, "python")).toEqual({ code: "return 3", problems: [] });
    expect(nodeCode('{"rows": [!! rows !!]}', scope, "json")).toEqual({ code: '{"rows": 3}', problems: [] });
  });
});

describe("what stands at a place of a document", () => {
  const text = '{"season": "spring", "beds": [{"crop": "beans", "rows": 3}, {"crop": "[!! crop !!]", "mulch": true}]}';
  const at = (piece: string) => placeAt(text, text.indexOf(piece));

  test("a name, with the object it is in, and a value, with its name or its place", () => {
    expect(at('"season"')).toEqual({ kind: "name", path: [], said: "season" });
    expect(at('"spring"')).toEqual({ kind: "value", path: ["season"], said: "spring" });
    expect(at('"rows"')).toEqual({ kind: "name", path: ["beds", 0], said: "rows" });
    expect(at("3}")).toEqual({ kind: "value", path: ["beds", 0, "rows"], said: 3 });
    expect(at('"[!! crop !!]"')).toEqual({ kind: "value", path: ["beds", 1, "crop"], said: "[!! crop !!]" });
    expect(at("true")).toEqual({ kind: "value", path: ["beds", 1, "mulch"], said: true });
  });

  test("nothing starts inside a word, at a list or an object, or past a mistake", () => {
    expect([at("pring"), at("[{"), at("{"), placeAt(text, text.length)]).toEqual([null, null, null, null]);
    const broken = '{"season": "spring" "beds": "x"}';
    expect(placeAt(broken, broken.indexOf('"spring"'))).not.toBeNull();
    expect(placeAt(broken, broken.indexOf('"x"'))).toBeNull();
  });
});
