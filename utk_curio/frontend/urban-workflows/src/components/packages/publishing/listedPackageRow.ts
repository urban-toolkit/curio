import { getAllNodeTypes } from "../../../registry/nodeRegistry";
import type { NodePackageMeta } from "../../../registry/types";
import { packageNameFromId } from "../../../services/packages";
import type { PackagePayload, PackageTemplatePayload } from "../../../services/packages";

/** The nodes of *held* as the registry has them, with what a card reads of each. */
function registeredNodes(held: NodePackageMeta): PackageTemplatePayload[] {
  const nodes: Pick<PackageTemplatePayload, "id" | "label" | "category" | "paletteOrder">[] = getAllNodeTypes()
    .filter((node) => node.package?.packageId === held.packageId && node.package.major === held.major)
    .map(({ id, label, category, paletteOrder }) => ({ id, label, category, paletteOrder: paletteOrder ?? null }));
  return nodes as PackageTemplatePayload[];
}

/**
 * The drawer's row of a package the dataflow lists by *dirName* and no listing
 * has: from the copy the registry holds (*held*) when it holds one, else from
 * the package's id alone.
 */
export function listedPackageRow(dirName: string, held?: NodePackageMeta): PackagePayload {
  const [packageId, major] = dirName.split("@");
  return {
    packageId,
    major: Number(major),
    version: held?.version ?? major,
    name: held?.name ?? packageNameFromId(packageId),
    publisher: held?.publisher ?? "",
    description: "",
    license: null,
    permissions: [],
    dependencies: { packages: {}, python: {}, js: {} },
    templates: held ? registeredNodes(held) : [],
    dirName,
    lineage: null,
    familyKey: dirName,
    channel: "stable",
    kind: held?.kind,
    createdAtMs: held?.createdAtMs,
  };
}
