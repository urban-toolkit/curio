/**
 * The line under a node's name says what the node is whatever it is called,
 * and a hover of it or of the node's icon says the rest (`nodeTypeLine`,
 * `nodeTypeTooltip`).
 */
import type { NodeDescriptor } from "../../registry/types";
import { nodeTypeLine, nodeTypeTooltip } from "../../utils/nodeTypeLine";

type Described = Pick<NodeDescriptor, "category" | "description" | "package">;

const DONUTS: Described = {
  category: "vis_grammar",
  description: "A donut per input.",
  package: { packageId: "curio.vega-lite", major: 1, version: "1.4.0", name: "Vega-Lite" },
};
const PYTHON: Described = {
  category: "computation",
  description: "Runs Python.",
  package: { packageId: "curio.builtin", major: 1, version: "1.0.2", name: "Curio" },
};

test("a renamed node says its type, then its package", () => {
  expect(nodeTypeLine("Park area in shade", "Donuts", DONUTS)).toBe("Donuts · Vega-Lite");
});

test("a renamed node of Curio's own says its type alone", () => {
  expect(nodeTypeLine("Open-air parks", "Python Computation", PYTHON)).toBe("Python Computation");
});

test("a node nobody renamed, called by its type already, says its package, or its category for one of Curio's own", () => {
  expect(nodeTypeLine("Donuts", "Donuts", DONUTS)).toBe("Vega-Lite");
  expect(nodeTypeLine("Python Computation", "Python Computation", PYTHON)).toBe("Compute");
});

test("a package named as its one node is not said twice", () => {
  const model: Described = {
    category: "computation",
    description: "",
    package: { packageId: "model.acme.trees", major: 1, version: "1.0.0", name: "Trees", kind: "model" },
  };
  expect(nodeTypeLine("Street trees", "Trees", model)).toBe("Trees");
  expect(nodeTypeLine("Trees", "Trees", model)).toBe("Compute");
});

test("a package with no name goes by its id, and a type with no descriptor by itself", () => {
  const unnamed = { ...DONUTS, package: { ...DONUTS.package!, name: undefined } };
  expect(nodeTypeLine("Parks", "Donuts", unnamed)).toBe("Donuts · curio.vega-lite");
  expect(nodeTypeLine("Parks", "gone", undefined)).toBe("gone");
  expect(nodeTypeLine("gone", "gone", undefined)).toBe("");
});

test("a hover says the type, what it does, and its package with its version, and what a fork is of", () => {
  expect(nodeTypeTooltip("Donuts", DONUTS)).toBe("Donuts\nA donut per input.\ncurio.vega-lite@1, version 1.4.0");
  const fork: Described = {
    ...DONUTS,
    description: " ",
    package: {
      packageId: "acme.charts",
      major: 2,
      version: "2.0.0",
      name: "Charts",
      lineage: { forkedFrom: { packageId: "curio.vega-lite", major: 1 }, root: { packageId: "curio.vega-lite", major: 1 } },
    },
  };
  expect(nodeTypeTooltip("Donuts", fork)).toBe("Donuts\nacme.charts@2, version 2.0.0\nFork of curio.vega-lite@1");
  expect(nodeTypeTooltip("gone", undefined)).toBe("gone");
});
