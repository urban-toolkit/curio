import React, { memo, useCallback, useState } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { AGENT_DRAG_MIME, type AgentCard } from "../../../../services/agents";
import { agentCategoryIcon, agentCategoryKey } from "./agentCategoryStyle";
import { PaletteRowMeta } from "../PaletteRowMeta";
import packageStyles from "../toolsMenuPackagePalette/ToolsMenuPackagePalette.module.css";
import rowStyles from "./AgentPaletteRow.module.css";
import { DetailsButton } from "../../../DetailsButton";
import { AgentDetailModal } from "../../../agents/catalog/AgentDetailModal";

/** Human label for a compatible-target kind. */
const HOOK_LABEL: Record<string, string> = {
  canvas: "Canvas",
  node: "Node",
  connection: "Connection",
};

/**
 * One installed-agent row in the AGENTS palette. Mirrors the Datasets/Packages
 * row structure (reusing the shared ``packageKind*`` classes): the row drags,
 * writing ``AGENT_DRAG_MIME`` so the canvas drop handler can attach the agent
 * (``MainCanvas``). In it, a category-tinted avatar, and a button showing the
 * name, the install coordinate, and a category-colored chip, which opens the
 * catalog drawer.
 */
export const AgentPaletteRow = memo(function AgentPaletteRow({
  agent,
  onOpen,
}: {
  agent: AgentCard;
  onOpen?: () => void;
}) {
  const key = agentCategoryKey(agent.category);
  const avatarClass = rowStyles[`avatar_${key}` as keyof typeof rowStyles];
  const tooltip = agent.purpose || agent.capabilities.join(" · ");
  // Show one pill per compatible target kind (Canvas / Node / Connection) so a
  // dual-compatible agent clearly advertises both. Deduped, order preserved.
  const hooks = Array.from(new Set(agent.hooks));

  const [detailsOpen, setDetailsOpen] = useState(false);

  const onDragStart = useCallback(
    (event: React.DragEvent) => {
      event.dataTransfer.setData(AGENT_DRAG_MIME, agent.dirName);
      event.dataTransfer.effectAllowed = "copy";
    },
    [agent.dirName],
  );

  return (
    <>
      {/* The cross-surface identity attribute, matching data-dataset-id on a
          dataset row and data-package-palette-coords on a package one: a card
          in the drawer and its row here share one identifier, which is what
          lets an install be asserted end to end without reading a hashed CSS
          class. */}
      <div
        className={`${packageStyles.packageKindRow} ${packageStyles.rowDrags}`}
        data-agent-coord={agent.dirName}
        draggable
        onDragStart={onDragStart}
      >
        <div
          className={`${packageStyles.packageKindRowDrag} ${avatarClass}`}
          aria-label="Drag onto a node or the canvas to attach"
          data-tooltip="Drag onto a node or the canvas to attach"
        >
          <FontAwesomeIcon icon={agentCategoryIcon(agent.category)} className={rowStyles.avatarIcon} />
        </div>
        <PaletteRowMeta
          className={packageStyles.packageKindRowMeta}
          onPress={onOpen}
          data-tooltip={tooltip}
        >
          <span className={packageStyles.packageKindRowLabel}>{agent.name}</span>
          <span className={rowStyles.coord} data-curio-code="true">{agent.dirName}</span>
          <span className={rowStyles.pills}>
            {hooks.map((h) => {
              const chipClass = rowStyles[`chip_${agentCategoryKey(h)}` as keyof typeof rowStyles];
              return (
                <span
                  key={h}
                  className={`${packageStyles.packageKindCategoryChip} ${chipClass}`}
                >
                  {HOOK_LABEL[h] ?? h}
                </span>
              );
            })}
          </span>
        </PaletteRowMeta>
        {/* The way into the agent's details, as every catalog card offers. */}
        <DetailsButton
          label={`View ${agent.name} details`}
          className={rowStyles.detailsButton}
          onClick={() => setDetailsOpen(true)}
        />
      </div>
      {/* Beside the row, not in it: React would hand the row a drag that starts
          in the window. */}
      {detailsOpen ? (
        <AgentDetailModal agent={agent} onClose={() => setDetailsOpen(false)} />
      ) : null}
    </>
  );
});
