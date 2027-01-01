/**
 * A node that holds a document of its package's grammar, on the page: its
 * Grammar tab is the code editor, in JSON, with the node's text output under it,
 * and a run sends the sandbox the document as one call of the package's
 * function. The nodes are the test package's, `test.garden-plans@1`, registered
 * from its manifest as the app registers any package's. Monaco is stubbed.
 *
 * - Garden Plan has a Widgets tab, which resolves the document for a run;
 *   Sowing Days has none, and its editor does it (NodeEditor).
 * - A document that is no JSON ends its run with where, and sends nothing.
 * - Above the document stands the function that takes it, with no call to write.
 * - What else the page tells a code node by, this one is too: it runs code for
 *   the agents' cards, holds no code of its own whatever its settings say, and a
 *   notebook gets its call.
 */
import React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

const mockFlow = {
  nodes: [{ id: "lengths", data: { nodeType: "curio.builtin/python-computation@1", title: "Lengths" } }],
  edges: [{ id: "e0", source: "lengths", sourceHandle: "out", target: "garden", targetHandle: "in" }],
};
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    dashboardOn: false, markDirty: jest.fn(), markNodeStale: jest.fn(), requestAutoRun: jest.fn(), playNodesUpTo: jest.fn(),
    workflowNameRef: { current: "A garden" }, isDashboardSource: () => false, markNodeExecuted: jest.fn(),
    markNodeErrored: jest.fn(), signalNodeExecDone: jest.fn(), ...mockFlow,
  }),
}));
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ connected: false, users: [], lockedNodes: {}, onRemote: jest.fn(() => jest.fn()) }),
}));

const mockSetDiagnosticsOptions = jest.fn();
const mockEditors: any[] = [];
jest.mock("@monaco-editor/react", () => {
  const React: typeof import("react") = require("react");
  const Editor = (props: any) => {
    React.useEffect(() => {
      let value = props.defaultValue ?? "";
      const editor = {
        getModel: () => null, getValue: () => value, setValue: (next: string) => { value = next; }, getPosition: () => null,
      };
      mockEditors.push({ editor, props });
      props.onMount?.(editor, { languages: { json: { jsonDefaults: { setDiagnosticsOptions: mockSetDiagnosticsOptions } } } });
    }, []);
    return React.createElement("div", { "data-testid": "monaco", "data-language": props.language, "data-path": props.path });
  };
  return { __esModule: true, default: Editor };
});

const mockFunctions = [
  { package: "test.garden-plans@1", module: "garden_plan", problem: null,
    functions: [{ name: "plan", call: "plan(document)", doc: "Each bed's plants, from the plan of a garden." }] },
];
jest.mock("../../services/packages/nodeFunctions", () => ({
  ...jest.requireActual("../../services/packages/nodeFunctions"),
  useNodeFunctions: () => ({ state: "ready", functions: { engine: "python", curio: [], modules: mockFunctions } }),
}));

import "../../registry/builtinBehaviors"; // side-effect: registers the built-in behaviors
import NodeEditor from "../../components/editing/NodeEditor";
import { loadEditor } from "../../components/editing/Editor";
import { nodeKindExecutable, nodeRunsCode } from "../../components/agents/content/reviewCard/reviewCardText";
import { trillToNotebook } from "../../NotebookConvertor";
import { documentRunOf } from "../../registry/declaredNodes";
import { clearPackageNodes, getNodeDescriptor } from "../../registry/nodeRegistry";
import { registerPackageTemplates } from "../../registry/packagesClient";
import { resolveEditorTabFlags } from "../../utils/canvasTemplateConfig";
import { NEEDS_PACKAGE } from "../../utils/nodeRunStatus";
import { GARDEN_PLAN, SOWING_DAYS, gardenPlans, gardenRules } from "../_support/gardenPlans";
import { openCategory } from "../_support/stripCategories";

const BUILT_IN = "curio.builtin/python-computation@1";

// The editor loads on demand (components/editing/Editor): here, before the first case.
beforeAll(loadEditor);
beforeAll(() => {
  clearPackageNodes();
  registerPackageTemplates([gardenPlans()]);
});
afterAll(() => clearPackageNodes());
beforeEach(() => {
  mockEditors.length = 0;
  mockSetDiagnosticsOptions.mockClear();
});

const SEASON = { name: "season", type: "choice", label: "Season", default: "spring", value: "fall", options: { choices: ["spring", "summer", "fall"] } };
const DOCUMENT = '{\n  "season": "[!! season !!]",\n  "plots": "[!! input_0 !!]",\n  "beds": [{ "name": "a", "crop": "Maize", "mulch": true }]\n}';
const CALL =
  'from garden_plan import plan\n\nreturn plan(checked({\n  "season": "fall",\n  "plots": input_0,\n'
  + '  "beds": [{ "name": "a", "crop": "Maize", "mulch": True }]\n}))';
const TABLE = { path: "art-lengths", dataType: "dataframe" };

/** A node of *nodeType* holding *document*, as UniversalNode mounts its editor, and how it is played. */
function mount(nodeType: string, document: string, data: Record<string, unknown> = {}) {
  const interpretCode = jest.fn();
  let send: ((code: string) => void) | undefined;
  const setOutputCallback = jest.fn();
  const flags = resolveEditorTabFlags(getNodeDescriptor(nodeType), null);
  const props: any = {
    ...flags,
    setSendCodeCallback: (next: any) => { send = next; },
    setOutputCallback,
    nodeType,
    readOnly: false,
    defaultValue: document,
    data: { nodeId: "garden", nodeType, pythonInterpreter: { interpretCode }, inputTypes: [], outputCallback: jest.fn(), ...data },
  };
  const { rerender, container, unmount } = render(<NodeEditor {...props} output={{ code: "", content: "" }} />);
  const shown = (output: Record<string, unknown>) => rerender(<NodeEditor {...props} output={output as any} />);
  return {
    container, unmount, shown, interpretCode, setOutputCallback,
    play: () => {
      shown({ code: "exec", content: "" });
      act(() => send!(document));
    },
  };
}

describe("its Grammar tab", () => {
  test("is the code editor in JSON, under its grammar's rules, with the text output below", () => {
    const { container, unmount } = mount(GARDEN_PLAN, DOCUMENT, { widgets: [SEASON], input: TABLE, inputSlots: [TABLE] });
    expect([...container.querySelectorAll(".nav-link")].map((tab) => tab.getAttribute("aria-label"))).toEqual(
      ["Widgets", "Grammar", "Provenance"]);
    const [monaco, ...others] = screen.getAllByTestId("monaco");
    expect(others).toEqual([]);
    expect([monaco.dataset.language, monaco.dataset.path]).toEqual(["json", "document-garden.json"]);
    expect(container.querySelector("[data-curio-node-output]")).not.toBeNull();
    // JSON's names and choices stand in quotes, where Monaco waits to be asked.
    expect(mockEditors[0].props.options).toMatchObject({
      quickSuggestions: { other: true, comments: false, strings: true }, wordBasedSuggestions: "off",
    });
    const last = () => mockSetDiagnosticsOptions.mock.calls[mockSetDiagnosticsOptions.mock.calls.length - 1][0].schemas;
    expect(last().map(({ fileMatch }: any) => fileMatch)).toEqual([["document-garden.json"]]);
    expect(last()[0].schema.properties).toEqual(gardenRules().properties);
    unmount();
    expect(last()).toEqual([]);
  });

  test("names the function that takes the document, and a click on it writes nothing", () => {
    const { container } = mount(GARDEN_PLAN, DOCUMENT, { widgets: [SEASON] });
    openCategory(container, "functions");
    const named = [...container.querySelectorAll<HTMLElement>("[data-function-tag]")];
    expect(named.map((tag) => [tag.textContent, tag.dataset.tooltip])).toEqual([
      ["plan", "plan(document). It takes this document as the node runs"],
    ]);
    expect(() => fireEvent.click(named[0])).not.toThrow();
    expect(mockEditors[0].editor.getValue()).toBe(DOCUMENT);
  });

  test("is the one shown when the node needs a package", () => {
    const { container, shown } = mount(GARDEN_PLAN, DOCUMENT, { widgets: [SEASON] });
    const active = () => container.querySelector(".nav-link.active")?.getAttribute("aria-label");
    fireEvent.click(container.querySelector('.nav-link[aria-label="Widgets"]')!);
    expect(active()).toBe("Widgets");
    shown({ code: NEEDS_PACKAGE, content: "" });
    expect(active()).toBe("Grammar");
  });
});

describe("a run", () => {
  test("sends the document as one call, a widget's value and an input in it", () => {
    const { play, interpretCode, setOutputCallback } = mount(GARDEN_PLAN, DOCUMENT, {
      widgets: [SEASON], input: TABLE, inputSlots: [TABLE],
    });
    play();
    expect(setOutputCallback.mock.calls).toEqual([]);
    expect(interpretCode).toHaveBeenCalledTimes(1);
    expect(interpretCode.mock.calls[0].slice(0, 3)).toEqual([DOCUMENT, CALL, TABLE]);
  });

  test("of a node with no Widgets tab does so too, and an empty document is an object with nothing in it", () => {
    for (const [document, argument] of [['{"crops": ["Peas"]}', '{"crops": ["Peas"]}'], ["", "{}"]]) {
      const { play, interpretCode } = mount(SOWING_DAYS, document);
      play();
      expect(interpretCode.mock.calls.map(([, sent]) => sent)).toEqual([
        `from garden_plan import sowing_days\n\nreturn sowing_days(checked(${argument}))`,
      ]);
      cleanup();
    }
  });

  test.each([
    ["with a Widgets tab", GARDEN_PLAN], ["with none", SOWING_DAYS],
  ])("of a document that is no JSON ends with where, %s", (_what, nodeType) => {
    const { play, interpretCode, setOutputCallback, container } = mount(nodeType, '{\n  "season": "spring"\n  "beds": []\n}');
    play();
    expect(interpretCode).not.toHaveBeenCalled();
    expect(setOutputCallback.mock.calls).toEqual([
      [{ code: "error", content: "Line 3, column 3 of the document: a comma is missing before this." }],
    ]);
    // It is no reference, which the Widgets tab lists.
    expect(container.querySelector('[aria-label="References that do not resolve"]')).toBeNull();
  });

  test("of a document that names a widget it lacks says so, as code does", () => {
    const { play, interpretCode, setOutputCallback, container } = mount(GARDEN_PLAN, DOCUMENT, { input: TABLE, inputSlots: [TABLE] });
    play();
    expect(interpretCode).not.toHaveBeenCalled();
    expect(setOutputCallback.mock.calls[0][0].content).toContain("[!! season !!]");
    expect(container.querySelector('[aria-label="References that do not resolve"]')?.textContent).toContain("[!! season !!]");
  });
});

describe("what else the page knows it by", () => {
  test("its template says which function takes its document; a chart's, a map's and a code node's say none", () => {
    expect(documentRunOf(GARDEN_PLAN)).toEqual({ run: "garden_plan:plan", rules: gardenRules() });
    expect(Object.keys((documentRunOf(GARDEN_PLAN)!.rules as any).properties)).toEqual(Object.keys(gardenRules().properties));
    expect([documentRunOf(BUILT_IN), documentRunOf("nobody.here/node@1"), documentRunOf(null)]).toEqual([null, null, null]);
    // A grammar that only its package's own script draws is no function's.
    const { templates, ...rest } = gardenPlans();
    const own = templates.map((template: any) => ({ ...template, id: `test.drawn/${template.templateId}@1` }));
    const [drawn] = registerPackageTemplates([{ ...rest, packageId: "test.drawn", templates: own, grammars: undefined }]);
    expect(drawn.document).toBeUndefined();
  });

  test("it holds no code, whatever its settings say", () => {
    const flags = resolveEditorTabFlags(getNodeDescriptor(GARDEN_PLAN), { hasCode: true, hasGrammar: false, hasWidgets: false });
    expect(flags).toMatchObject({ code: false, grammar: true, widgets: false });
  });

  test("the agents' cards take it for a node that runs", () => {
    expect([nodeRunsCode(GARDEN_PLAN), nodeKindExecutable({ nodeType: GARDEN_PLAN } as any)]).toEqual([true, true]);
  });

  test("a notebook gets its call, with no check of Curio's in it", () => {
    const notebook = trillToNotebook({ dataflow: { name: "A garden", nodes: [
      { id: "garden", type: GARDEN_PLAN, content: DOCUMENT, metadata: { widgets: [SEASON] } },
    ], edges: [] } } as any);
    const text = notebook.cells.map((cell: any) => [cell.source].flat().join("")).join("\n");
    expect(text).toContain('return plan({\n  "season": "fall",');
    expect(text).not.toContain("checked");
  });
});
