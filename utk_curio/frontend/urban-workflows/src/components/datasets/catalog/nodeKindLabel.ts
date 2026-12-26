import { formatNodeTypeLabel } from "../../../services/datasetLineage/datasetLineageResolver";
import { templateLabel } from "../../../registry/templateLabels";

/**
 * A node's kind as the palette names it: its template's label when an
 * installed package has the template, else its type in words. A template id is
 * not always its label: `edit-features` is Map Editor.
 */
export function nodeKindLabel(nodeType: string | null | undefined): string {
  return (nodeType && templateLabel(nodeType)) || formatNodeTypeLabel(nodeType ?? undefined);
}
