import { tryGetNodeDescriptor } from "../../registry/nodeRegistry";
import { getCurrentProjectId } from "../../registry/projectPackagesStore";
import readStarters from "../starters";
import type { Starter } from "../StarterProvider";

/**
 * The starters of *nodeType*, a node of a package only the open dataflow's
 * owner has (`ownersCopy`), read from her store now: she can save the package
 * again at any time, so the page keeps none of them. The registry reads her
 * packages again beside them, for the node's widgets.
 *
 * None when either read fails, so no code goes with widgets of another read.
 * `null` once the canvas shows another dataflow.
 */
export async function ownersStarters(nodeType: string): Promise<((type: string) => Starter[]) | null> {
  // Required here, when needed: the registry brings every node kind's code.
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const { refreshPackageRegistry } = require("../../registry/packageRegistryBootstrap") as
    typeof import("../../registry/packageRegistryBootstrap");
  const dataflowId = getCurrentProjectId();
  const listedBefore = tryGetNodeDescriptor(nodeType);
  const [starters] = await Promise.all([readStarters(dataflowId), refreshPackageRegistry()]);
  if (getCurrentProjectId() !== dataflowId) return null;
  // The registry makes every descriptor anew from a listing it reads, so the
  // same one as before means that it could not read it.
  const listed = tryGetNodeDescriptor(nodeType) !== listedBefore;
  return (type: string) => (listed ? starters.filter((starter: Starter) => starter.type === type) : []);
}
