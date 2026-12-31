import React, { memo, useCallback, useSyncExternalStore } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useReactFlow, useStoreApi } from "reactflow";

import {
  endModelCardDrag,
  isModelPackage,
  nodeLinkedModelIds,
  writeModelCardDrag,
  type PackagePayload,
} from "../../../../services/packages";
import { modelLabelCount, modelRuntimeLabel } from "../../../models/catalog/modelFacts";
import { resolveIconRef } from "../../../../registry/iconRegistry";
import { subscribeToRegistry, tryGetNodeDescriptor } from "../../../../registry/nodeRegistry";
import { focusLinkedNodes } from "../../../../utils/focusDatasetNodes";
import { useNotebookViewContext } from "../../../../providers/flow/notebookViewContext";
import { useToastContext } from "../../../../providers/ToastProvider";
import { DetailsButton } from "../../../DetailsButton";
import { PaletteRowMeta } from "../PaletteRowMeta";
import packageStyles from "../toolsMenuPackagePalette/ToolsMenuPackagePalette.module.css";
import { paletteItemAttrs } from "../toolsPaletteDismiss";
import rowStyles from "./ModelPaletteRow.module.css";

/** The icon a node's manifest names, or the cube until the registry has the node. */
const iconOf = (templateId: string) => tryGetNodeDescriptor(templateId)?.icon ?? resolveIconRef(null);

/**
 * One model package in the MODELS palette. Mirrors the Datasets and Agents
 * rows (reusing the shared `packageKind*` classes): the row drags, writing the
 * model's card drag, which a node takes as its model and the canvas as the
 * model's node (as from the Model Catalog drawer). In it, the icon of each of
 * the model's nodes, a button showing the name, the package folder and two
 * chips, and the way into the details. The button selects the canvas nodes that
 * run this model, as a dataset row's selects the nodes that load its dataset.
 */
export const ModelPaletteRow = memo(function ModelPaletteRow({
  model,
  onOpenDetails,
}: {
  model: PackagePayload;
  onOpenDetails: (model: PackagePayload) => void;
}) {
  const reactFlow = useReactFlow();
  const flowStore = useStoreApi();
  const { reveal } = useNotebookViewContext();
  const { showToast } = useToastContext();
  const modelId = model.packageId;

  const selectOnCanvas = useCallback(
    (e: React.SyntheticEvent) => {
      e.stopPropagation();
      e.preventDefault();
      const isLinked = (n: { id: string; data: any }) =>
        nodeLinkedModelIds(n.data).includes(modelId);
      if (focusLinkedNodes(reactFlow, flowStore, isLinked, reveal) === 0) {
        showToast("No nodes on the canvas use this model", "info");
      }
    },
    [modelId, reactFlow, flowStore, showToast, reveal],
  );
  // Read again once the registry has the nodes of a model just added.
  useSyncExternalStore(subscribeToRegistry, () => model.templates.map(({ id }) => iconOf(id).iconName).join());
  if (!isModelPackage(model)) return null;

  return (
    // The cross-surface identity attribute, matching data-dataset-id on a
    // dataset row and data-agent-coord on an agent one.
    <div
      className={`${packageStyles.packageKindRow} ${packageStyles.rowDrags}`}
      data-model-id={modelId}
      {...paletteItemAttrs("models", modelId)}
      draggable
      onDragStart={(event) => {
        writeModelCardDrag(event.dataTransfer, model);
      }}
      onDragEnd={() => endModelCardDrag()}
    >
      <div
        className={`${packageStyles.packageKindRowDrag} ${rowStyles.avatar_model}`}
        aria-label="Drag onto a node that runs a model"
        data-tooltip="Drag onto a node that runs a model"
      >
        {model.templates.map(({ id }) => (
          <FontAwesomeIcon
            key={id}
            icon={iconOf(id)}
            className={rowStyles.avatarIcon}
          />
        ))}
      </div>
      <PaletteRowMeta
        className={packageStyles.packageKindRowMeta}
        onPress={selectOnCanvas}
        data-tooltip={model.description || model.name}
      >
        <span className={packageStyles.packageKindRowLabel}>{model.name}</span>
        <span className={rowStyles.modelId} data-curio-code="true">{model.dirName}</span>
        <span className={rowStyles.pills}>
          <span className={`${packageStyles.packageKindCategoryChip} ${rowStyles.chip_model}`}>
            {modelRuntimeLabel(model)}
          </span>
          <span className={packageStyles.packageKindCategoryChip}>{modelLabelCount(model)}</span>
        </span>
      </PaletteRowMeta>
      {/* The way into the model's details, as every catalog card offers. */}
      <DetailsButton
        label={`View ${model.name} details`}
        className={rowStyles.detailsButton}
        onClick={() => onOpenDetails(model)}
      />
    </div>
  );
});
