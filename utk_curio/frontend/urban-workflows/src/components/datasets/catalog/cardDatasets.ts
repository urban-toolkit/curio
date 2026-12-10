/**
 * The datasets a Data Catalog card stands for, and their usage, for every
 * request of one dataset the card makes: its Delete, its Remove's question and
 * the "Used in projects" list of its details.
 */
import { datasetCatalogApi, type DatasetDataflowUsageRef } from "../../../services/datasetCatalog";
import { isLayerGroupId } from "../../../services/datasetCatalog/datasetCatalogTypes";

/** A card as these read it: its id, and a layer group's layers. */
export interface CardIds {
  id: string;
  groupLayerIds?: readonly string[] | null;
}

/** The datasets the card *dataset* stands for, each by its own id: a layer
 *  group's layers, since the group's id names no dataset of the store (its
 *  Add to project and Remove take each layer too), else the dataset itself. */
export function datasetIdsOf(dataset: CardIds): string[] {
  const layers = isLayerGroupId(dataset.id) ? dataset.groupLayerIds ?? [] : [];
  return layers.length > 0 ? [...layers] : [dataset.id];
}

/** The dataflows that use the datasets *ids*, from the usage of each
 *  (`datasetUsage`): each dataflow once, by name as the usage read sorts
 *  them, with each of its nodes that uses one of them once, and `codeOnly`
 *  where its nodes load one of them through node code alone. The usage of
 *  one id is that id's own read. */
export async function usageOf(ids: readonly string[]): Promise<DatasetDataflowUsageRef[]> {
  if (ids.length === 1) return datasetCatalogApi.datasetUsage(ids[0]);
  const byFlow = new Map<string, DatasetDataflowUsageRef>();
  for (const flows of await Promise.all(ids.map((id) => datasetCatalogApi.datasetUsage(id)))) {
    for (const flow of flows) {
      const seen = byFlow.get(flow.dataflowId);
      if (!seen) {
        byFlow.set(flow.dataflowId, flow);
        continue;
      }
      const known = new Set((seen.nodes ?? []).map((node) => node.nodeId));
      const nodes = [...(seen.nodes ?? []), ...(flow.nodes ?? []).filter((node) => !known.has(node.nodeId))];
      byFlow.set(flow.dataflowId, {
        ...seen,
        nodes,
        // Rows that list no nodes keep the larger of their counts.
        nodeCount: nodes.length > 0 ? nodes.length : Math.max(seen.nodeCount ?? 0, flow.nodeCount ?? 0),
        codeOnly: Boolean(seen.codeOnly || flow.codeOnly),
      });
    }
  }
  const name = (flow: DatasetDataflowUsageRef) => (flow.dataflowName ?? "").toLowerCase();
  return Array.from(byFlow.values()).sort((a, b) => (name(a) < name(b) ? -1 : name(a) > name(b) ? 1 : 0));
}
