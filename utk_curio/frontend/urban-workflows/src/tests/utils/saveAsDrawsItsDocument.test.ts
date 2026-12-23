/**
 * Save as package node keeps a chart or a map drawing.
 *
 * The page gives a template the hook its `behavior` names, and one that names
 * none the hook of a node that runs its code (registry/packagesClient). The
 * save named none, so a copy of a chart or a map held its document and never
 * drew it: Play left the node running for good.
 *
 * The nodes are the shipped templates, registered as the app registers them,
 * and each copy is registered from the manifest the save sends.
 */
import fs from "fs";
import path from "path";

// vega and vega-lite ship ESM that Jest's default transform skips; nothing
// here compiles a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

// First, as in packagesClient.test.ts: the behaviors, then what reads them.
import "../../registry/builtinBehaviors";
import { withPackageStarter } from "../../adapters/node";
import { CURIO_UNIVERSAL_NODE_TYPE } from "../../constants";
import { isInteractionHandle } from "../../contracts/interactionEdges";
import { getBehavior } from "../../registry/behaviorRegistry";
import { clearPackageNodes, getNodeDescriptor } from "../../registry/nodeRegistry";
import { registerPackageTemplates } from "../../registry/packagesClient";
import { toApiPayload, type PackagePayload } from "../../services/packages";
import { buildSaveAsInstallDraft } from "../../utils/palettePackageFactoryDraft";

const PACKAGES = path.resolve(__dirname, "../../../../../../packages");
const OF_A_DOCUMENT = ["behavior", "grammarId", "bidirectional"];

/** A manifest's package as `GET /api/packages` lists it (`package_payload`). */
function listed(manifest: any): Parameters<typeof registerPackageTemplates>[0][number] {
  const { major } = manifest.compatibility;
  return {
    packageId: manifest.id,
    major,
    version: manifest.version,
    name: manifest.name,
    publisher: manifest.publisher,
    description: "",
    license: null,
    permissions: [],
    lineage: null,
    templates: manifest.templates.map((template: any) => ({
      id: `${manifest.id}/${template.id}@${major}`,
      templateId: template.id,
      label: template.label,
      category: template.category,
      engine: template.engine,
      description: "",
      icon: null,
      iconRef: null,
      behavior: template.behavior ?? null,
      paletteOrder: null,
      editor: template.editor,
      hasCode: Boolean(template.hasCode),
      hasWidgets: Boolean(template.hasWidgets),
      hasGrammar: Boolean(template.hasGrammar),
      grammarId: template.grammarId ?? null,
      badge: null,
      inputPorts: template.inputPorts,
      outputPorts: template.outputPorts,
      source: template.source ?? null,
      bidirectional: Boolean(template.bidirectional),
      containerStyle: null,
      hasProvenance: null,
    })),
  };
}

/** *manifest*'s package as the picker offers it for a node to be saved into. */
function asInstalled(manifest: any): PackagePayload {
  return { ...listed(manifest), dependencies: manifest.dependencies } as unknown as PackagePayload;
}

/** The manifest Save as package node sends for a node of *nodeType*, saved into a new package or into *installed*. */
function saved(nodeType: string, data: Record<string, unknown> = {}, installed?: any): any {
  const draft = buildSaveAsInstallDraft({
    canvasNode: {
      id: "n1",
      type: CURIO_UNIVERSAL_NODE_TYPE,
      position: { x: 0, y: 0 },
      data: { nodeId: "n1", nodeType, code: "{}", ...data },
    },
    target: installed ? { kind: "installed", package: asInstalled(installed) } : { kind: "new" },
  });
  expect(draft).not.toBeNull();
  return toApiPayload(draft!).manifest;
}

beforeAll(() => {
  registerPackageTemplates(
    ["curio.builtin@1", "curio.media@1"].map((dirName) =>
      listed(JSON.parse(fs.readFileSync(path.join(PACKAGES, dirName, "manifest.json"), "utf8")))),
  );
});

afterAll(() => clearPackageNodes());

test.each([
  ["an Autark node", "curio.builtin/autk-grammar@1"],
  ["Media's Mosaic Map", "curio.media/mosaic-map@1"],
  ["a Vega-Lite chart", "curio.builtin/vis-vega@1"],
])("a copy of %s draws its document as the node does", (_name, nodeType) => {
  const node = getNodeDescriptor(nodeType);
  const [copy] = registerPackageTemplates([listed(saved(nodeType))]);

  expect(node.behavior).toBeTruthy();
  expect(copy.behavior).toBe(node.behavior);
  expect(copy.grammarId).toBe(node.grammarId);
  // The node's own hook, which also opens a new node of it with the document saved.
  expect(copy.adapter.useNodeBehavior).toBe(withPackageStarter(getBehavior(node.behavior!)!));
  // Its interaction dot too, among the node's handles.
  expect(copy.adapter.handles.some((handle) => isInteractionHandle(handle.id))).toBe(true);
  expect(copy.adapter.handles.map((handle) => handle.id)).toEqual(node.adapter.handles.map((handle) => handle.id));
});

test("a copy of a node that runs its code says nothing of a document", () => {
  const [template] = saved("curio.builtin/python-computation@1", { code: "return input_0" }).templates;
  expect(template.editor).toBe("code");
  for (const key of OF_A_DOCUMENT) expect(template).not.toHaveProperty(key);
});

test("a chart stays a chart when a code node joins its package", () => {
  // The server keeps what a draft leaves out of a chart it still calls a chart
  // (`_onto_installed_package` in packages/builder/factory.py).
  const chart = saved("curio.builtin/vis-vega@1");
  const { templates } = saved("curio.builtin/python-computation@1", { code: "return input_0" }, chart);
  expect(templates.map((template: any) => [template.id, template.editor, template.behavior])).toEqual([
    [chart.templates[0].id, "grammar", "vega"],
    ["python-computation", "code", undefined],
  ]);
});

test("a chart whose settings give it a code editor is saved as a node that runs its code", () => {
  const settings = { editor: "code", engine: "python", hasCode: true, hasGrammar: false };
  const [template] = saved("curio.builtin/vis-vega@1", { packageTemplateConfig: settings }).templates;
  expect(template.editor).toBe("code");
  for (const key of OF_A_DOCUMENT) expect(template).not.toHaveProperty(key);
});
