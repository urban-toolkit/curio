/**
 * A package template that behaves as the Autark node (`behavior:
 * "autk-grammar"`), as Media's Mosaic Map does, registered as `packagesClient`
 * registers one. Suites that check a rule keyed on the Autark node run it for
 * such a template too: it draws with the node's own behavior, so it must be
 * drawn, laid out, linked and exported the same way.
 */
import { clearPackageNodes, registerNode } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";

/** Media's map, versioned as a palette drop writes it. */
export const AUTARK_TEMPLATE = "curio.media/mosaic-map@1";

/** Registers {@link AUTARK_TEMPLATE}, with *inputPorts* when a suite gives some; undo it with {@link clearAutarkTemplate}. */
export function registerAutarkTemplate(
  id: string = AUTARK_TEMPLATE,
  inputPorts: Array<{ types: string[]; cardinality: string }> = [{ types: ["GEODATAFRAME", "DATAFRAME", "RASTER"], cardinality: "1" }],
): void {
  const descriptor = {
    id,
    source: "package",
    package: { packageId: id.split("/")[0], major: 1, version: "1.0.0", name: "Media", publisher: "Curio" },
    category: "vis_grammar",
    label: "Mosaic Map",
    icon: {},
    inputPorts,
    outputPorts: [{ types: ["GEODATAFRAME", "DATAFRAME", "RASTER"], cardinality: "1" }],
    behavior: "autk-grammar",
    editor: "grammar",
    grammarId: "autk-grammar",
    badge: "AUTK",
    inPalette: true,
    description: "",
    hasCode: false,
    hasWidgets: true,
    hasGrammar: true,
    adapter: { handles: [], editor: null, container: {}, useNodeBehavior: () => ({}) },
  } as unknown as NodeDescriptor;
  registerNode(descriptor);
}

/** Drops every package template a suite registered. */
export function clearAutarkTemplate(): void {
  clearPackageNodes();
}
