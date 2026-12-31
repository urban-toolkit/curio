/**
 * Save as package node makes a copy that is the node: a chart or a map draws
 * its document, and every node Curio ships runs, draws and opens as its
 * template declares.
 *
 * The page gives a template the hook its `behavior` names, and one that names
 * none the hook of a node that runs its code (registry/packagesClient). A copy
 * of a chart that named none held its document and never drew it: Play left
 * the node running for good.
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
import { getBehavior, registerBehavior } from "../../registry/behaviorRegistry";
import { clearPackageNodes, getNodeDescriptor } from "../../registry/nodeRegistry";
import { registerPackageTemplates } from "../../registry/packagesClient";
import { STARTER_CODE, toApiPayload } from "../../services/packages";
import { buildSaveAsInstallDraft } from "../../utils/palettePackageFactoryDraft";
import {
  listedPackage,
  nodeTypeOf,
  PACKAGES,
  shippedManifest,
  shippedManifests,
  shippedSource,
} from "../_support/shippedPackages";

/** What a template says of the document its nodes draw. */
const OF_A_DOCUMENT = ["grammarId", "bidirectional", "starterIsContent", "view"];

/**
 * What a copy does not take from its node: its id and its label, which it gets
 * as it is saved, its place in the palette, what its dataflows are filed under,
 * and the backend of its package.
 */
const NOT_COPIED = [
  "id", "label", "icon", "badge", "paletteOrder", "dataflowCategories", "backendHandler",
];

/** Every node Curio ships: its type, its package's manifest and its template. */
const SHIPPED: [string, any, any][] = shippedManifests().flatMap((manifest) =>
  manifest.templates.map((template: any) => [nodeTypeOf(manifest, template), manifest, template]));

/** What Save as package node sends for a node of *nodeType*, saved into a new package or into *installed*. */
function payload(nodeType: string, data: Record<string, unknown> = {}, installed?: any): any {
  const draft = buildSaveAsInstallDraft({
    canvasNode: {
      id: "n1",
      type: CURIO_UNIVERSAL_NODE_TYPE,
      position: { x: 0, y: 0 },
      data: { nodeId: "n1", nodeType, code: "{}", ...data },
    },
    target: installed ? { kind: "installed", package: listedPackage(installed) } : { kind: "new" },
  });
  expect(draft).not.toBeNull();
  return JSON.parse(JSON.stringify(toApiPayload(draft!)));
}

/** The manifest it sends. */
function saved(nodeType: string, data: Record<string, unknown> = {}, installed?: any): any {
  return payload(nodeType, data, installed).manifest;
}

/** What *template* declares that a copy takes. */
function declared(template: any): any {
  return Object.fromEntries(Object.entries(template).filter(([key]) => !NOT_COPIED.includes(key)));
}

/** What a new node of *template* holds on the canvas: its starter, and the
 *  widgets that come with it. A template with no starter, a Simple View's,
 *  leaves its node none until one is set. */
function dropped(manifest: any, template: any): Record<string, unknown> {
  const opensWithAStarter = template.source || manifest.kind === "model";
  return { code: shippedSource(manifest, template), widgets: opensWithAStarter ? template.widgets : undefined };
}

beforeAll(() => {
  registerPackageTemplates(shippedManifests().map(listedPackage));
});

afterAll(() => clearPackageNodes());

test.each(SHIPPED)("a copy of %s declares all that its node does", (nodeType, manifest, template) => {
  const [copy] = saved(nodeType, dropped(manifest, template)).templates;
  // A Python Computation with nothing in it is saved with starter code, in a file of its own.
  if (!template.source) delete copy.source;
  expect(declared(copy)).toEqual(declared(template));
});

test("a copy takes every key a template may declare but the ones said here", () => {
  const schema = JSON.parse(fs.readFileSync(path.join(PACKAGES, "../docs/schemas/node-package.v4.json"), "utf8"));
  const keys = Object.keys(schema.$defs.template.properties);
  const inACopy = new Set(SHIPPED.flatMap(([nodeType, manifest, template]) =>
    Object.keys(saved(nodeType, dropped(manifest, template)).templates[0])));
  expect(keys.filter((key) => !inACopy.has(key) && !NOT_COPIED.includes(key))).toEqual([]);
});

test.each([
  ["an Autark node", "curio.builtin/autk-grammar@1", "{}", true],
  ["Media's Mosaic Map", "curio.media/mosaic-map@1", "{}", true],
  ["a Vega-Lite chart", "curio.builtin/vis-vega@1", "{}", true],
  ["a Simple View", "curio.builtin/vis-simple@1", undefined, true],
  ["a Data Pool", "curio.builtin/data-pool@1", undefined, true],
  ["a Map Editor", "curio.builtin/edit-features@1", "return curio_apply_edits(input_0, [])", true],
  ["a Data Summary", "curio.builtin/data-summary@1", "return input_0", false],
  ["a Data Export", "curio.builtin/data-export@1", "return input_0", false],
  ["a Note", "curio.builtin/note@1", "# Heights", false],
])("a copy of %s draws as the node does", (_name, nodeType, code, hasInteractionDot) => {
  const node = getNodeDescriptor(nodeType);
  const [copy] = registerPackageTemplates([listedPackage(saved(nodeType, { code }))]);

  expect(node.behavior).toBeTruthy();
  expect(copy.behavior).toBe(node.behavior);
  expect(copy.grammarId).toBe(node.grammarId);
  // The node's own hook, which also opens a new node of it with what was saved.
  const hook = getBehavior(node.behavior!)!;
  expect(copy.adapter.useNodeBehavior).toBe(code ? withPackageStarter(hook) : hook);
  // Its interaction dot too, among the node's handles.
  expect(copy.adapter.handles.some((handle) => isInteractionHandle(handle.id))).toBe(hasInteractionDot);
  expect(copy.adapter.handles.map((handle) => handle.id)).toEqual(node.adapter.handles.map((handle) => handle.id));
  // And its size on the canvas.
  expect(copy.adapter.container).toEqual(node.adapter.container);
});

test("a copy of a node that runs its code says nothing of a document", () => {
  const [template] = saved("curio.builtin/python-computation@1", { code: "return input_0" }).templates;
  expect(template.editor).toBe("code");
  expect(template.behavior).toBe("code");
  for (const key of OF_A_DOCUMENT) expect(template).not.toHaveProperty(key);
});

test("a chart stays a chart when a code node joins its package", () => {
  // The server keeps what a draft leaves out of a chart it still calls a chart
  // (`_onto_installed_package` in packages/builder/factory.py).
  const chart = saved("curio.builtin/vis-vega@1");
  const { templates } = saved("curio.builtin/python-computation@1", { code: "return input_0" }, chart);
  expect(templates.map((template: any) => [template.id, template.editor, template.behavior])).toEqual([
    [chart.templates[0].id, "grammar", "vega"],
    ["python-computation", "code", "code"],
  ]);
});

test("a chart whose settings give it a code editor is saved as a node that runs its code", () => {
  const settings = { editor: "code", engine: "python", hasCode: true, hasGrammar: false };
  const [template] = saved("curio.builtin/vis-vega@1", { packageTemplateConfig: settings }).templates;
  expect(template.editor).toBe("code");
  expect(template.behavior).toBe("code");
  for (const key of OF_A_DOCUMENT) expect(template).not.toHaveProperty(key);
});

test("a behavior a package brings stays in that package, whose script a page needs for it", () => {
  registerBehavior("acme-dial", () => ({}) as never);
  const acme = {
    id: "ai.acme.dials", version: "1.0.0", name: "Dials", publisher: "Acme", compatibility: { major: 1 },
    templates: [{
      id: "dial", label: "Dial", category: "vis_simple", engine: "javascript", editor: "code",
      hasCode: true, behavior: "acme-dial", inputPorts: [], outputPorts: [{ types: ["VALUE"], cardinality: "1" }],
    }],
  };
  registerPackageTemplates([listedPackage(acme)]);

  expect(saved("ai.acme.dials/dial@1", { code: "return 1;" }).templates[0].behavior).toBe("code");
  expect(saved("ai.acme.dials/dial@1", { code: "return 1;" }, acme).templates[0].behavior).toBe("acme-dial");
});

test("a package's step that names no behavior runs its code, and only that package's backend runs what it names", () => {
  const says = { containerStyle: { nodeWidth: 640 }, hasProvenance: false };
  const acme = {
    id: "ai.acme.steps", version: "1.0.0", name: "Steps", publisher: "Acme", compatibility: { major: 1 },
    templates: [{
      id: "count", label: "Count", category: "computation", engine: "python", editor: "code",
      hasCode: true, inputPorts: [], outputPorts: [{ types: ["VALUE"], cardinality: "1" }],
      backendHandler: "word-count", ...says,
    }],
  };
  registerPackageTemplates([listedPackage(acme)]);

  const [elsewhere] = saved("ai.acme.steps/count@1", { code: "return 1" }).templates;
  expect(elsewhere).toMatchObject({ behavior: "code", ...says });
  expect(elsewhere).not.toHaveProperty("backendHandler");
  const [again] = saved("ai.acme.steps/count@1", { code: "return 1" }, acme).templates;
  expect(again).toMatchObject({ behavior: "code", backendHandler: "word-count", ...says });
});

describe("a node's widgets", () => {
  const VIEW = "curio.builtin/vis-simple@1";
  const [ITS_TIME_COLUMN] = shippedManifest("curio.builtin@1").templates.find(({ id }: any) => id === "vis-simple").widgets;

  test("a Simple View's Time column is its copy's, and a new node of the copy hands it on again", () => {
    const set = [{ ...ITS_TIME_COLUMN, value: "walked_s" }];
    const manifest = saved(VIEW, { code: undefined, widgets: set });
    const walked = [{ ...ITS_TIME_COLUMN, default: "walked_s" }];
    expect(manifest.templates[0].widgets).toEqual(walked);

    // A new node of the copy holds none of its own until its field is set.
    const [copy] = registerPackageTemplates([listedPackage(manifest)]);
    expect(saved(copy.id, { code: undefined }, manifest).templates[0].widgets).toEqual(walked);
  });

  test("a loader whose code names a dataset itself is saved with none", () => {
    const [copy] = saved("curio.builtin/data-loading@1", { code: 'return curio_load_dataset("a.b@1")' }).templates;
    expect(copy).not.toHaveProperty("widgets");
  });
});

describe("a node saved into a package that holds another", () => {
  const LOADER = "curio.builtin/data-loading@1";

  test("two nodes of one template have a file each, and the first is sent for the server to keep", () => {
    const first = payload(LOADER, { title: "Stops", code: "return 1" });
    const sent = payload(LOADER, { title: "Zones", code: "return 2" }, first.manifest);
    const [stops, zones] = sent.manifest.templates;
    expect([stops.label, zones.label]).toEqual(["Stops", "Zones"]);
    expect(stops).toEqual(first.manifest.templates[0]);
    expect(zones.source).not.toBe(stops.source);

    expect(sent.saved).toBe(zones.id);
    expect(sent.sources).toEqual({
      // The placeholder the server puts the installed file back for (`preserve_unedited_sources`).
      [stops.id]: { filename: stops.source.split("/")[1], code: STARTER_CODE },
      [zones.id]: { filename: zones.source.split("/")[1], code: "return 2" },
    });
  });

  test("a node saved over the one of its name takes its id, and nothing else of it", () => {
    const first = payload(LOADER, { title: "Stops", code: "return 1" });
    const sent = payload("curio.builtin/note@1", { title: "stops", code: "# Stops" }, first.manifest);
    expect(sent.saved).toBe("data-loading");
    const [note, ...others] = sent.manifest.templates;
    expect(others).toEqual([]);
    expect(note).toMatchObject({
      id: "data-loading", label: "stops", behavior: "note", source: "sources/data-loading.md",
      iconRef: shippedManifest("curio.builtin@1").templates.find(({ id }: any) => id === "note").iconRef,
    });
    expect(note).not.toHaveProperty("loadsDataset");
    expect(sent.sources).toEqual({ "data-loading": { filename: "data-loading.md", code: "# Stops" } });
  });

  test.each([
    ["a loader", LOADER, { code: "return [!! n !!]", widgets: [{ name: "n", type: "number", default: 3 }] }],
    ["a chart", "curio.builtin/vis-vega@1", { code: '{"mark": "bar"}' }],
    ["a Note", "curio.builtin/note@1", { code: "# Stops" }],
  ])("%s with nothing in it leaves the text of the template it is of there", (_name, nodeType, data) => {
    const first = payload(nodeType, data);
    const [stops] = registerPackageTemplates([listedPackage(first.manifest)]);
    const sent = payload(stops.id, { code: "" }, first.manifest);
    // It names its file and sends no text: the server keeps the installed one.
    expect(sent.manifest.templates).toEqual(first.manifest.templates);
    expect(sent.sources).toEqual({});
    // Saved anywhere else, it takes none of it.
    const [elsewhere] = payload(stops.id, { code: "" }).manifest.templates;
    expect(elsewhere).not.toHaveProperty("widgets");
  });
});

describe("what the save says of the node beside its template", () => {
  const media = shippedManifest("curio.media@1");

  test("in a new package: the package it is of", () => {
    const sent = payload("curio.media/mosaic-map@1");
    expect(sent.savedFrom).toBe("curio.media@1");
    expect(sent).not.toHaveProperty("saved");
  });

  test("in another package: that, and which template is the saved node", () => {
    const sent = payload("curio.builtin/spatial-join@1", { code: "return input_0" }, media);
    expect(sent.savedFrom).toBe("curio.builtin@1");
    expect(sent.saved).toBe("spatial-join");
  });

  test("in its own package: only which template it is", () => {
    const sent = payload("curio.media/mosaic-map@1", {}, media);
    expect(sent).not.toHaveProperty("savedFrom");
    expect(sent.saved).toBe("mosaic-map");
  });
});
