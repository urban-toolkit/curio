import { NODE_CATEGORY_SHORT_LABEL } from "../constants/nodeCategoryShortLabels";
import { BUILTIN_PACKAGE_ID } from "../registry/packageKeys";
import type { NodeDescriptor } from "../registry/types";
import { formatForkOfSubtitle } from "../services/packages/forkPackageLineage";

type Described = Pick<NodeDescriptor, "category" | "description" | "package">;

/**
 * The line under a node's name, which says what the node is whatever it is
 * called: its type, then its package ("Donuts · Vega-Lite"). A node nobody
 * renamed is called by its type already, so its line says where the type comes
 * from: its package, or its category for one of Curio's own.
 *
 * *name* is the name the node shows, and *type* its template's label.
 */
export function nodeTypeLine(name: string, type: string, descriptor: Described | undefined): string {
  const pkg = descriptor?.package;
  const from = pkg && pkg.packageId !== BUILTIN_PACKAGE_ID ? pkg.name || pkg.packageId : "";
  // A package named as its one node is not said twice.
  const said = from === type ? "" : from;
  if (name !== type) return said ? `${type} · ${said}` : type;
  return said || (descriptor ? NODE_CATEGORY_SHORT_LABEL[descriptor.category] : "");
}

/** What a hover of a node's icon or of that line says: the type, what it does,
 *  and the package that has it, with its version. */
export function nodeTypeTooltip(type: string, descriptor: Described | undefined): string {
  const pkg = descriptor?.package;
  return [
    type,
    descriptor?.description?.trim(),
    pkg ? `${pkg.packageId}@${pkg.major}, version ${pkg.version}` : "",
    pkg?.lineage ? formatForkOfSubtitle(pkg.lineage).title : "",
  ]
    .filter(Boolean)
    .join("\n");
}
