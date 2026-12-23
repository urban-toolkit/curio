/**
 * A built-in node saved with Save as package node, registered as
 * `packagesClient` registers a package's template. The copy declares what its
 * node declares, so a suite that checks a rule about a built-in node runs it
 * for such a copy too: it is linked, laid out, exported and run alike.
 */
import { registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";

const SAVED = "ai.test.saved";

/**
 * Registers the saved node *name*, a Python code node but for what it
 * *declares*, whose code its package keeps in *source*; returns its type.
 * `clearPackageNodes` takes it out.
 */
export function registerSavedNode(name: string, declares: Partial<NodeDescriptor>, source?: string): string {
  const id = `${SAVED}/${name}@1`;
  registerNode({
    source: "package",
    package: { packageId: SAVED, major: 1, version: "1.0.0", name: "Saved nodes", publisher: "Test", source },
    category: "computation",
    label: name,
    icon: {},
    inputPorts: [],
    outputPorts: [],
    behavior: "code",
    engine: "python",
    editor: "code",
    inPalette: true,
    description: "",
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    adapter: { handles: [], editor: null, container: {}, useNodeBehavior: () => ({}) },
    ...declares,
    id,
  } as unknown as NodeDescriptor);
  return id;
}
