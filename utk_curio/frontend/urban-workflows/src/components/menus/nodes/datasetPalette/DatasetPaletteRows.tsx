import React, { memo, useCallback, useMemo, useState } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faDatabase, faChevronDown, faChevronUp } from "@fortawesome/free-solid-svg-icons";
import {
  beginDatasetDrag,
  beginDatasetDragWith,
  createOsmGroupDragPayload,
  endDatasetDrag,
  writeDatasetDragData,
  DATASET_FORMAT_LABEL,
  layerGroupFormat,
  DatasetCatalogItem,
  datasetDisplayTitle,
  datasetSource,
  datasetSubtitle,
  datasetProvenanceLabel,
  shownFormat,
  type DatasetPaletteGroup,
} from "../../../../services/datasetCatalog";
import {
  absoluteDate,
  datasetCountCompact as datasetCount,
  relativeTimeOrEmpty as relativeTime,
} from "../../../datasets/catalog/datasetDetailHelpers";
import packageStyles from "../toolsMenuPackagePalette/ToolsMenuPackagePalette.module.css";
import { PaletteRowMeta } from "../PaletteRowMeta";
import { paletteItemAttrs } from "../toolsPaletteDismiss";
import rowStyles from "./DatasetPaletteRows.module.css";

import { DatasetConnectionBadge } from "../../../datasets/catalog/DatasetConnectionBadge";
import { useReactFlow, useStoreApi } from "reactflow";
import { isNodeLinkedToAnyDataset } from "../../../../services/datasetCatalog";
import { focusLinkedNodes } from "../../../../utils/focusDatasetNodes";
import { useNotebookViewContext } from "../../../../providers/flow/notebookViewContext";
import { useToastContext } from "../../../../providers/ToastProvider";
import { CopyButton } from "../../../CopyButton";
import { DetailsButton } from "../../../DetailsButton";
import { useDatasetDetails } from "../../../datasets/catalog/datasetDetailsContext";
import { datasetReferenceCode } from "../../../../services/datasetCatalog";


/**
 * An id with a break opportunity after each `.` and before its `@version`, so a
 * long one wraps where it reads instead of losing the version (#527).
 */
export function breakableId(text: string | null | undefined): React.ReactNode {
  if (!text) return text;
  return text.split(/([.@])/).map((part, index) => {
    if (part === ".") return <React.Fragment key={index}>.<wbr /></React.Fragment>;
    if (part === "@") return <React.Fragment key={index}><wbr />@</React.Fragment>;
    return part;
  });
}

export const DatasetRow = memo(function DatasetRow({
  dataset,
  here,
  exactTime = false,
}: {
  dataset: DatasetCatalogItem;
  /** The dataflow the list is of. What another one saved says which one. */
  here?: string | null;
  /** Another row beside it reads the same (`datasetLookAlikes`): it says the
   *  day and the time, not how long ago. */
  exactTime?: boolean;
}) {
  const count = datasetCount(dataset);
  const time = exactTime ? absoluteDate(dataset.updatedAt) : relativeTime(dataset.updatedAt);
  const metaParts = [count, time].filter(Boolean).join(" · ");
  const tooltipParts = [datasetDisplayTitle(dataset), metaParts].filter(Boolean);
  const format = shownFormat(dataset);
  const formatChipClass =
    rowStyles[`chip_${format}` as keyof typeof rowStyles] ?? rowStyles.formatChip;

  const reactFlow = useReactFlow();
  const flowStore = useStoreApi();
  const { reveal } = useNotebookViewContext();
  const { showToast } = useToastContext();
  const { openDatasetDetails } = useDatasetDetails();

  const selectOnCanvas = useCallback(
    (e: React.SyntheticEvent) => {
      e.stopPropagation();
      e.preventDefault();
      // A node is linked when it references this dataset by any means:
      //  - created from the palette (datasetSource) or dropped onto it
      //    (datasetRefs / appliedDatasets) - including a group-created node that
      //    references this layer among its members;
      //  - producer: the node that generated this computed dataset.
      const isLinked = (n: { id: string; data: any }) =>
        isNodeLinkedToAnyDataset(n.data, [dataset.id]) || n.id === dataset.producerNodeId;
      if (focusLinkedNodes(reactFlow, flowStore, isLinked, reveal) === 0) {
        showToast("No nodes on the canvas use this dataset", "info");
      }
    },
    [dataset.id, dataset.producerNodeId, reactFlow, flowStore, showToast, reveal],
  );

  return (
    <div
      className={`${packageStyles.packageKindRow} ${packageStyles.rowDrags}`}
      data-dataset-id={dataset.id}
      data-tooltip={tooltipParts.join(" · ")}
      {...paletteItemAttrs("datasets", dataset.id)}
      draggable
      onDragStart={(event) => {
        writeDatasetDragData(event.dataTransfer, beginDatasetDrag(dataset));
      }}
      onDragEnd={() => endDatasetDrag()}
    >
      <div
        className={`${packageStyles.packageKindRowDrag} ${rowStyles.datasetRowDrag}`}
        // An icon and a format chip: named for what dragging the row does.
        aria-label={`Drag ${datasetDisplayTitle(dataset)} onto the canvas`}
      >
        <FontAwesomeIcon
          icon={faDatabase}
          className={`${packageStyles.packageKindDragIcon} ${rowStyles.datasetDragIcon}`}
        />
        <span className={`${rowStyles.iconBadge} ${formatChipClass}`}>
          {DATASET_FORMAT_LABEL[format]}
        </span>
      </div>
      <PaletteRowMeta className={packageStyles.packageKindRowMeta} onPress={selectOnCanvas}>
        <span className={rowStyles.datasetRowTitle}>{datasetDisplayTitle(dataset)}</span>
        <span className={rowStyles.datasetRowId}>
          {datasetSource(dataset, here) ?? breakableId(datasetSubtitle(dataset))}
        </span>

        <div className={rowStyles.rowMeta}>
          <span className={packageStyles.packageKindCategoryChip}>
            {datasetProvenanceLabel(dataset.origin, dataset.format)}
          </span>

          {metaParts ? <span className={rowStyles.rowMetaText}>{metaParts}</span> : null}
          <DatasetConnectionBadge dataset={dataset} className={rowStyles.connBadge} />
        </div>
      </PaletteRowMeta>
      {/* The rail sits beside the code editor, so this is where someone
          writing a node needs the reference. It is outside the row's own
          button, which selects the dataset's nodes on the canvas (#206). */}
      <CopyButton
        value={datasetReferenceCode(dataset)}
        label="Copy dataset reference"
        className={rowStyles.copyButton}
      />
      {/* The way into the dataset's details, as every catalog card offers. */}
      <DetailsButton
        label={`View ${datasetDisplayTitle(dataset)} details`}
        className={rowStyles.detailsButton}
        onClick={() => openDatasetDetails(dataset.id, { fallbackDataset: dataset })}
      />
    </div>
  );
});

/**
 * Collapsible parent row for a multilayer OSM PBF import. Its header drags the
 * whole import; expanding it reveals the individual layer datasets, each a
 * {@link DatasetRow}, which drags alone. Grouping is computed upstream by
 * ``groupDatasetsForPalette``.
 */
export const DatasetGroupRow = memo(function DatasetGroupRow({
  group,
}: {
  group: DatasetPaletteGroup;
}) {
  const [open, setOpen] = useState(false);
  const layerCount = group.members.length;
  const time = relativeTime(group.updatedAt);
  // An OSM PBF or a GeoPackage import, as its id says, or the layers of one
  // Discovery download, which say their own format.
  const groupFormat = layerGroupFormat(group);
  const formatLabel = DATASET_FORMAT_LABEL[groupFormat];
  const formatChipClass = rowStyles[`chip_${groupFormat}`] ?? rowStyles.formatChip;
  // The caret's name, to a screen reader and in its tooltip: it shows only a chevron.
  const caretLabel = `${open ? "Collapse" : "Expand"} ${group.title}: ${formatLabel} import with ${layerCount} layer${layerCount === 1 ? "" : "s"}`;
  // Dragging the parent creates one node loading ALL layers (the full import).
  const dragPayload = useMemo(() => createOsmGroupDragPayload(group), [group]);

  const reactFlow = useReactFlow();
  const flowStore = useStoreApi();
  const { reveal } = useNotebookViewContext();
  const { showToast } = useToastContext();

  // Highlight every node linked to this import: any node referencing a member
  // layer (individual-layer or dropped-on nodes), the full-group node (its
  // datasetSource is the group id), or a layer's producer. Mirrors the single
  // DatasetRow highlight so the parent behaves consistently.
  const selectOnCanvas = useCallback(
    (e: React.SyntheticEvent) => {
      e.stopPropagation();
      e.preventDefault();
      const linkIds = [group.groupId, ...group.members.map((m) => m.id)];
      const producerIds = new Set(
        group.members.map((m) => m.producerNodeId).filter(Boolean) as string[],
      );
      const isLinked = (n: { id: string; data: any }) =>
        isNodeLinkedToAnyDataset(n.data, linkIds) || producerIds.has(n.id);
      if (focusLinkedNodes(reactFlow, flowStore, isLinked, reveal) === 0) {
        showToast("No nodes on the canvas use this dataset", "info");
      }
    },
    [group.groupId, group.members, reactFlow, flowStore, showToast, reveal],
  );

  return (
    <div className={rowStyles.groupBlock} data-osm-group-id={group.groupId}>
      {/* The tooltip is the header's, so an expanded member shows its own, and
          the icon's box, the nearer target, says what dragging it does. */}
      <div
        className={`${rowStyles.groupHeader} ${packageStyles.rowDrags}`}
        data-dataset-id={group.groupId}
        data-tooltip={`${group.title} · ${formatLabel} · ${layerCount} layer${layerCount === 1 ? "" : "s"}`}
        {...paletteItemAttrs("datasets", group.groupId)}
        draggable
        onDragStart={(event) => {
          writeDatasetDragData(event.dataTransfer, beginDatasetDragWith(dragPayload));
        }}
        onDragEnd={() => endDatasetDrag()}
      >
        <div
          className={`${packageStyles.packageKindRowDrag} ${rowStyles.datasetRowDrag} ${rowStyles.groupIconBox}`}
          aria-label={`Drag to add all ${layerCount} layer${layerCount === 1 ? "" : "s"} as one dataset`}
          data-tooltip={`Drag to add all ${layerCount} layer${layerCount === 1 ? "" : "s"} as one dataset`}
        >
          <FontAwesomeIcon
            icon={faDatabase}
            className={`${packageStyles.packageKindDragIcon} ${rowStyles.datasetDragIcon}`}
          />
          <span className={`${rowStyles.iconBadge} ${formatChipClass}`}>
            {formatLabel}
          </span>
        </div>
        {/* Meta area highlights linked nodes (like a single row); the caret
            button owns expand/collapse so the two actions don't conflict. */}
        <PaletteRowMeta className={rowStyles.groupMetaButton} onPress={selectOnCanvas}>
          <span className={packageStyles.packageKindRowLabel}>{group.title}</span>
          <div className={rowStyles.rowMeta}>
            <span className={packageStyles.packageKindCategoryChip}>Imported</span>
            {time ? <span className={rowStyles.rowMetaText}>{time}</span> : null}
          </div>
        </PaletteRowMeta>
        <button
          type="button"
          className={rowStyles.groupCaretButton}
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          aria-label={caretLabel}
          data-tooltip={caretLabel}
        >
          <FontAwesomeIcon
            icon={open ? faChevronUp : faChevronDown}
            className={rowStyles.groupCaret}
          />
        </button>
      </div>
      {open ? (
        <div className={rowStyles.groupMembers} role="group" aria-label={`${group.title} layers`}>
          {group.members.map((member) => (
            <DatasetRow
              key={`${member.origin}:${member.id}`}
              dataset={member}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
});
