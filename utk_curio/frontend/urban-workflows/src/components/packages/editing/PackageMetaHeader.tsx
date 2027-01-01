import React, { useCallback, useMemo } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faHourglassHalf } from "@fortawesome/free-solid-svg-icons";
import type { NodeDescriptor, NodePackageMeta } from "../../../registry/types";
import { formatForkOfSubtitle } from "../../../services/packages";
import { requestWaitText, type EditorRequest, type RequestViewer } from "../../../services/editorRequests";
import { useShowInPalette } from "../../nodes/paletteRow";
import { useHeaderIconDragClick } from "../../../utils/headerIconDragClick";
import styles from "./PackageMetaHeader.module.css";

export interface PackageMetaHeaderProps {
  /** The node's descriptor, and the package it comes from. */
  descriptor: Pick<NodeDescriptor, "id" | "package"> & { package: NodePackageMeta };
  /** What an invited editor asked the dataflow's owner to add. */
  request: EditorRequest;
  viewer: RequestViewer | null;
  suggestionActive: boolean;
}

/**
 * The WAITING pill of a node whose package, or a model dropped on it, an
 * invited editor asked the dataflow's owner to add, and she has not reviewed
 * yet (`editorRequests.ts`): on the editor's canvas it waits for her, and on
 * hers she is asked. A click shows the node's row in its palette, or its
 * model's. Which package a node comes from is said under its name, by its icon
 * and in its menu, so no other node has a pill for it.
 */
export function PackageMetaHeader({ descriptor, request, viewer, suggestionActive }: PackageMetaHeaderProps) {
  const pkg = descriptor.package;
  const coord = `${pkg.packageId}@${pkg.major}`;
  const isModel = pkg.kind === "model";

  const tooltip = useMemo(() => {
    const lines = [coord];
    if (pkg.lineage != null) {
      const fork = formatForkOfSubtitle(pkg.lineage);
      lines.push(fork.text);
      if (fork.title) lines.push(fork.title);
    }
    lines.push(requestWaitText(request, viewer));
    lines.push(isModel ? "Click to show this model in the Models palette" : "Click to show this node in the Packages palette");
    return lines.join("\n");
  }, [coord, pkg.lineage, request, viewer, isModel]);

  const showInPalette = useShowInPalette();
  const show = useCallback(() => {
    if (!suggestionActive) showInPalette(descriptor);
  }, [descriptor, showInPalette, suggestionActive]);
  const press = useHeaderIconDragClick(show);

  return (
    <div className={styles.pills} style={suggestionActive ? { pointerEvents: "none" } : undefined}>
      <button
        type="button"
        className={styles.packageBadge}
        data-tooltip={tooltip}
        data-curio-waits-for-owner="true"
        aria-label={`Open package ${coord} in ${isModel ? "Models" : "Packages"} palette`}
        {...press}
      >
        <FontAwesomeIcon icon={faHourglassHalf} aria-hidden />
        WAITING
      </button>
    </div>
  );
}
