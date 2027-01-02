/**
 * The rules of the documents open on the page, as Monaco checks and completes
 * them. Monaco has one setting for all the JSON editors of a page, which this
 * module alone writes: each open document has the rules of its own grammar, and
 * a chart's editor that opens beside them takes none of them away. What a wrong
 * word is called is Curio's, as its run calls it, and a chip is no mistake.
 * Monaco itself is not mounted under Jest: `test_package_documents_e2e.py` is
 * the page's own.
 */
import { renderHook } from "@testing-library/react";
import { useCodeReferences } from "../../../components/editing/widgets/monacoCodeReferences";
import { checkJson, documentPath, useDocumentRules, withMeanings } from "../../../components/editing/documentRules";
import type { ReferenceScope } from "../../../utils/references/codeReferences";
import { gardenRules } from "../../_support/gardenPlans";

function fakeMonaco() {
  const setDiagnosticsOptions = jest.fn();
  return { monaco: { languages: { json: { jsonDefaults: { setDiagnosticsOptions } } } }, set: setDiagnosticsOptions };
}

/** The files Monaco checks by rules now, each with the title of its rules. */
const checked = (set: jest.Mock) =>
  set.mock.calls[set.mock.calls.length - 1][0].schemas.map(({ fileMatch, schema }: any) => [fileMatch, schema.title]);

const GARDEN = { run: "garden_plan:plan", rules: gardenRules() };
const SOWING = { run: "garden_plan:sowing_days", rules: gardenRules("sowing-days") };

describe("the one setting of the page", () => {
  test("a JSON editor alone is checked as JSON, and nothing is fetched for it", () => {
    const { monaco, set } = fakeMonaco();
    checkJson(monaco);
    expect(set).toHaveBeenCalledWith({
      validate: true, enableSchemaRequest: false, schemaRequest: "ignore", schemaValidation: "error", schemas: [],
    });
  });

  test("each document open has its own rules, a chart's editor beside them none, and a closed one is gone", () => {
    const { monaco, set } = fakeMonaco();
    const garden = renderHook(() => useDocumentRules(monaco, documentPath("a"), GARDEN));
    const sowing = renderHook(() => useDocumentRules(monaco, documentPath("b"), SOWING));
    const both = [[["document-a.json"], GARDEN.rules.title], [["document-b.json"], SOWING.rules.title]];
    expect(checked(set)).toEqual(both);

    // As a chart's editor does when it opens (GrammarEditor).
    checkJson(monaco);
    expect(checked(set)).toEqual(both);

    garden.unmount();
    expect(checked(set)).toEqual(both.slice(1));
    sowing.unmount();
    expect(checked(set)).toEqual([]);
  });

  test("the rules are read as the sandbox reads them, whatever draft they name", () => {
    const { monaco, set } = fakeMonaco();
    const rules = { ...GARDEN.rules, $schema: "http://json-schema.org/draft-07/schema#" };
    const { unmount } = renderHook(() => useDocumentRules(monaco, documentPath("a"), { ...GARDEN, rules }));
    expect(set.mock.calls[0][0].schemas[0].schema.$schema).toBe("https://json-schema.org/draft/2020-12/schema");
    unmount();
  });

  test("a document whose rules could not be read is checked as JSON, and any other node asks nothing", () => {
    const { monaco, set } = fakeMonaco();
    const { unmount } = renderHook(() => useDocumentRules(monaco, documentPath("a"), { run: GARDEN.run }));
    expect(checked(set)).toEqual([]);
    unmount();
    set.mockClear();
    renderHook(() => useDocumentRules(monaco, undefined, null)).unmount();
    renderHook(() => useDocumentRules(undefined, documentPath("a"), GARDEN)).unmount();
    expect(set).not.toHaveBeenCalled();
  });

  test("the path of a document is a name of its own that Monaco reads as it is", () => {
    // `*`, `?`, `[`, `{` and `!` mean something in Monaco's patterns.
    const paths = ["node-1_a", "a*", "a?", "a[b]", "{a,b}", "!a", "a b", "a.b", "é"].map(documentPath);
    expect(new Set(paths).size).toBe(paths.length);
    for (const path of paths) expect(path).toMatch(/^document-[\w.-]+\.json$/);
  });
});

describe("what it suggests in a document", () => {
  const model = (path: string, line = "") => ({
    uri: { path: `/${path}` },
    getValueInRange: ({ startColumn, endColumn }: any) => line.slice(startColumn - 1, endColumn - 1),
  }) as any;
  const given = [
    { label: '"Maize"', documentation: "tall, in the middle of a bed", insertText: '"Maize"' },
    { label: '"Beans"', documentation: "climb on maize, and feed the soil", insertText: '"Beans"' },
  ];
  const provider = (suggestions: unknown[] | null) => ({
    triggerCharacters: [" ", ":", '"'],
    provideCompletionItems: jest.fn(async () => suggestions && { suggestions, incomplete: false }),
  }) as any;
  const ask = (suggestions: unknown[] | null, path = documentPath("a")): Promise<any> =>
    withMeanings(provider(suggestions)).provideCompletionItems(model(path), {} as any, {} as any, {} as any) as Promise<any>;

  let close: () => void;
  beforeEach(() => {
    close = renderHook(() => useDocumentRules(fakeMonaco().monaco, documentPath("a"), GARDEN)).unmount;
  });
  afterEach(() => close());

  test("each choice has its meaning in its row, in the order of the rules", async () => {
    const { suggestions, incomplete } = await ask(given);
    expect(incomplete).toBe(false);
    expect(suggestions.map(({ label }: any) => label)).toEqual([
      { label: '"Maize"', description: "tall, in the middle of a bed" },
      { label: '"Beans"', description: "climb on maize, and feed the soil" },
    ]);
    // Monaco sorts by this, and by the label without it.
    expect([...suggestions].sort((a, b) => a.sortText.localeCompare(b.sortText))).toEqual(suggestions);
    expect(suggestions[0]).toMatchObject({ insertText: '"Maize"', documentation: "tall, in the middle of a bed" });
  });

  test("what every choice says alike is no meaning of one of them", async () => {
    const alike = ['"spring"', '"fall"'].map((label) => ({ label, documentation: "When the beds are planted" }));
    expect((await ask(alike)).suggestions.map(({ label }: any) => label.description)).toEqual(["", ""]);
    expect((await ask(alike.slice(0, 1))).suggestions[0].label.description).toBe("When the beds are planted");
    expect((await ask([{ label: "{}" }])).suggestions[0].label).toEqual({ label: "{}", description: "" });
  });

  test.each([
    ["a quote just typed before a bracket", '{ "crop": "| }', '"', 15],
    ["a word with no closing quote", '{ "crop": "Ma| }', '"Ma', 17],
    ["a quote that belongs to the text and closes nothing", '{ "crop": "Ma|\\"', '"Ma', 16],
    ["a text with both quotes", '{ "crop": "|Ma" }', '"Ma"', 15],
    ["an empty text", '{ "crop": "|" }', '""', 13],
    ["no text at all", '{ "crop": tr|e }', "tre", 14],
  ])("a pick takes the place of what was typed alone: %s", async (_what, marked, takes, end) => {
    const column = marked.indexOf("|") + 1;
    const line = marked.replace("|", "");
    const range = { startLineNumber: 1, startColumn: 11, endLineNumber: 1, endColumn: end };
    const { suggestions } = await (withMeanings(provider([{ ...given[0], range }]))
      .provideCompletionItems(model(documentPath("a"), line), { lineNumber: 1, column } as any, {} as any, {} as any) as Promise<any>);
    expect(model("", line).getValueInRange(suggestions[0].range)).toBe(takes);
  });

  test("a chart's suggestions are Monaco's, as they come", async () => {
    expect((await ask(given, "grammar-a.json")).suggestions).toEqual(given);
    expect(await ask(null)).toBeNull();
    expect(withMeanings(provider([])).triggerCharacters).toEqual([" ", ":", '"']);
  });
});

describe("what it underlines in a document", () => {
  const TEXT = '{\n  "season": "sprin",\n  "plots": [!! input_0 !!],\n  "bed": []\n}';
  const scope: ReferenceScope = { widgets: [], inputs: [{ slot: 0 }] };

  /** A marker over the first *piece* of TEXT, as Monaco's JSON part gives it. */
  function marker(piece: string, message: string) {
    const before = TEXT.slice(0, TEXT.indexOf(piece)).split("\n");
    const startLineNumber = before.length;
    const startColumn = before[before.length - 1].length + 1;
    return { startLineNumber, startColumn, endLineNumber: startLineNumber, endColumn: startColumn + piece.length, message };
  }

  function shown(markers: any[], language: "document" | "json", rules?: Record<string, unknown>) {
    let now = markers;
    const setModelMarkers = jest.fn((_model: unknown, _owner: string, next: any[]) => { now = next; });
    const model = {
      uri: "file:///document-a.json",
      getValue: () => TEXT,
      getOffsetAt: ({ lineNumber, column }: any) =>
        TEXT.split("\n").slice(0, lineNumber - 1).reduce((sum, line) => sum + line.length + 1, 0) + column - 1,
    };
    const monaco = { editor: { getModelMarkers: () => now, setModelMarkers, onDidChangeMarkers: (listen: any) => { told = listen; return { dispose: jest.fn() }; } } };
    let told: (uris: unknown[]) => void = () => undefined;
    renderHook(() => useCodeReferences({ getModel: () => model }, monaco, scope, language, { hideJsonMarkers: true, rules }));
    // Monaco tells of its own change of them, which changes nothing more.
    const sets = setModelMarkers.mock.calls.length;
    told([model.uri]);
    expect(setModelMarkers.mock.calls.length).toBe(sets);
    return now.map(({ message }) => message);
  }

  const choice = marker('"sprin"', 'Value is not accepted. Valid values: "spring", "summer", "fall".');
  const name = marker('"bed"', "Property bed is not allowed.");
  const missing = marker("{", 'Missing property "beds".');
  const chip = marker("!!", "Value expected");

  test("a wrong word says what its run will say, any other mistake Monaco's words, and a chip is none", () => {
    expect(shown([choice, name, missing, chip], "document", GARDEN.rules)).toEqual([
      "'sprin' is not one of its choices. Did you mean spring? It takes spring, summer, fall",
      "there is no 'bed' here. Did you mean beds? It takes beds, plots, season, spacing, title",
      'Missing property "beds".',
    ]);
  });

  test("a chart's spec keeps Monaco's words", () => {
    expect(shown([choice, chip], "json")).toEqual([choice.message]);
  });
});
