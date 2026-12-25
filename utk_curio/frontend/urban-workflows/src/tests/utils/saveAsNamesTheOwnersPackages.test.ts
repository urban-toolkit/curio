/**
 * Save as package node on someone else's dataflow says which of the owner's
 * packages the copy may need.
 *
 * The canvas draws the owner's nodes from the listing of the packages that
 * dataflow uses (`GET /api/packages/dataflows/<id>`), which names, for each,
 * every module its nodes can import and the package that ships it. The account
 * that saves lacks those packages, so the save sends that list, and the models
 * of the owner's that the node's code loads, for the server to name those the
 * copy needs.
 *
 * The packages are registered as the app registers them, and the payload is
 * the one Save and Export send.
 */

// vega and vega-lite ship ESM that Jest's default transform skips; nothing
// here compiles a chart.
jest.mock("vega", () => ({}), { virtual: true });
jest.mock("vega-lite", () => ({}), { virtual: true });

// First, as in packagesClient.test.ts: the behaviors, then what reads them.
import "../../registry/builtinBehaviors";
import { CURIO_UNIVERSAL_NODE_TYPE } from "../../constants";
import { clearPackageNodes, setOwnersCopies } from "../../registry/nodeRegistry";
import { registerPackageTemplates } from "../../registry/packagesClient";
import { toApiPayload } from "../../services/packages";
import { buildSaveAsInstallDraft } from "../../utils/palettePackageFactoryDraft";
import { listedPackage } from "../_support/shippedPackages";

const DEPTH = "ai.test.flood-tools/depth@1";
/** The owner's package, as every listing gives it. */
const FLOOD_TOOLS = listedPackage({
  id: "ai.test.flood-tools", version: "1.0.0", name: "Flood tools", publisher: "Ana", compatibility: { major: 1 },
  templates: [{
    id: "depth", label: "Depth", category: "computation", engine: "python", editor: "code", hasCode: true,
    behavior: "code", source: "sources/depth.py",
    inputPorts: [], outputPorts: [{ types: ["JSON"], cardinality: "1" }],
  }],
});
/** What the listing of her dataflow's packages adds to it. */
const MODULES = {
  flood_helpers: { package: "ai.test.flood-tools@1", name: "Flood tools" },
  terrain_helpers: { package: "ai.test.terrain@1", name: "Terrain tools" },
};

/** A model package of hers, whose weights Curio downloads when *model* has a `fetch`. */
function modelPackage(id: string, name: string, model: Record<string, unknown> = {}) {
  return listedPackage({
    id, version: "1.0.0", name, publisher: "Ana", compatibility: { major: 1 }, kind: "model",
    model: { type: "image-segmentation", ...model }, templates: [],
  });
}

/** What the save of a node of her package that holds *code* sends. */
function saved(code: string) {
  const draft = buildSaveAsInstallDraft({
    canvasNode: {
      id: "n1", type: CURIO_UNIVERSAL_NODE_TYPE, position: { x: 0, y: 0 },
      data: { nodeId: "n1", nodeType: DEPTH, code },
    },
    target: { kind: "new" },
  });
  expect(draft).not.toBeNull();
  return toApiPayload(draft!);
}

afterEach(() => {
  clearPackageNodes();
  setOwnersCopies(null);
});

describe("a node of a package that only the dataflow's owner has", () => {
  beforeEach(() => {
    registerPackageTemplates([{ ...FLOOD_TOOLS, readOnly: true, ownersCopy: true, importableModules: MODULES }]);
  });

  test("the save sends the package that ships each module its code can import", () => {
    expect(saved("return [1]").ownersModules).toEqual(MODULES);
  });

  test("and each model of hers its code loads, by the id the code names it by", () => {
    setOwnersCopies([modelPackage("ai.test.street-trees", "Street trees"), modelPackage("ai.test.roofs", "Roofs")]);
    expect(saved('a = curio_load_model("ai.test.street-trees")\nreturn [1]').ownersModels).toEqual({
      "ai.test.street-trees": { package: "ai.test.street-trees@1", name: "Street trees" },
    });
    expect(saved('a = curio_load_model("ai.test.street-trees@1")\nreturn [1]').ownersModels).toEqual({
      "ai.test.street-trees@1": { package: "ai.test.street-trees@1", name: "Street trees" },
    });
  });

  test("with whose weights they are, for a model whose weights Curio downloads", () => {
    const fetch = { files: [] };
    setOwnersCopies([
      modelPackage("ai.test.street-trees", "Street trees", { fetch, publisher: "A lab" }),
      modelPackage("ai.test.roofs", "Roofs", { fetch }),
    ]);
    const code = 'a = curio_load_model("ai.test.street-trees")\nb = curio_load_model("ai.test.roofs")\nreturn [1]';
    expect(saved(code).ownersModels).toEqual({
      "ai.test.street-trees": { package: "ai.test.street-trees@1", name: "Street trees", weightsFrom: "A lab" },
      "ai.test.roofs": { package: "ai.test.roofs@1", name: "Roofs", weightsFrom: "its publisher" },
    });
  });

  test("a model that is none of hers is not said to be", () => {
    setOwnersCopies([modelPackage("ai.test.roofs", "Roofs")]);
    expect(saved('a = curio_load_model("ai.test.street-trees")\nreturn [1]')).not.toHaveProperty("ownersModels");
  });
});

test("a node of the account's own package, on its own dataflow, names nothing of an owner's", () => {
  registerPackageTemplates([FLOOD_TOOLS]);
  const sent = saved('a = curio_load_model("ai.test.street-trees")\nreturn [1]');
  expect(sent).not.toHaveProperty("ownersModules");
  expect(sent).not.toHaveProperty("ownersModels");
});
