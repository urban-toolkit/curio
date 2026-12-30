/**
 * What the page keeps of a menu (`options.choicesFrom`), wherever it copies or
 * saves a node's widgets: the input its choices come from and its pick, and none
 * of the list its control was drawn with. A node saved as a package node declares
 * the same menu, its pick as the default.
 */
import type { NodeDescriptor } from "../../registry/types";

const mockDesc = {
  id: "curio.builtin/python-computation@1", label: "Python Computation", category: "computation", editor: "code",
  hasCode: true, hasWidgets: true, inputPorts: [{ types: ["DATAFRAME"], cardinality: "1" }],
  outputPorts: [{ types: ["DATAFRAME"], cardinality: "1" }], source: "package",
  package: { packageId: "curio.builtin", major: 1, version: "1.0.0" },
} as unknown as NodeDescriptor;
jest.mock("../../registry/packageRegistryBootstrap", () => ({ refreshPackageRegistry: jest.fn() }));
jest.mock("../../registry/nodeRegistry", () => ({ tryGetNodeDescriptor: () => mockDesc }));
jest.mock("../../utils/flowNodeCanonicalType", () => ({ getFlowNodeCanonicalType: () => mockDesc.id }));

import { toApiPayload } from "../../services/packages";
import { buildSaveAsInstallDraft } from "../../utils/palettePackageFactoryDraft";
import { withMenu } from "../../utils/references/codeReferences";
import { normalizeWidgets, pickedSlotsOf } from "../../utils/widgets/widgetModel";

const MENU = {
  name: "scheme", type: "choice", label: "Scheme", default: "", value: "Kessler",
  options: { choicesFrom: "input_2.schemes", display: "radio" },
};
const DATA = {
  name: "data", type: "dataset", label: "Data", default: "",
  options: { pickedBy: "input_1", choices: { elm: "data.test.elms" } },
};

test("a save writes the input and the pick, and nothing of the list", () => {
  const [read] = normalizeWidgets([MENU]);
  const drawn = withMenu(read, [{ slot: 2, dataType: "dict", value: { schemes: ["WSM6", "Kessler"] } }]);
  expect(drawn.menu).toEqual({ choices: ["WSM6", "Kessler"], note: null });
  expect(JSON.parse(JSON.stringify(normalizeWidgets([drawn])))).toEqual([MENU]);
});

test("a run hands on what is above a menu as it hands on any input, and reads its circle", () => {
  expect(pickedSlotsOf([MENU, DATA])).toEqual([1]);
  expect(pickedSlotsOf([MENU, DATA], true)).toEqual([1, 2]);
});

test("a node saved as a package node declares its menu, with the pick as its default", () => {
  const draft = buildSaveAsInstallDraft({
    canvasNode: {
      id: "n1", position: { x: 0, y: 0 },
      data: { nodeType: mockDesc.id, code: "return [!! scheme !!]", widgets: [MENU] },
    } as any,
    target: { kind: "new" },
  });
  const [template] = toApiPayload(draft!).manifest.templates as Array<Record<string, unknown>>;
  const { value, ...declared } = MENU;
  expect(template.widgets).toEqual([{ ...declared, default: value }]);
});
