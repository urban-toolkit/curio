import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faEllipsis, faMinus, faPen, faThumbtack } from "@fortawesome/free-solid-svg-icons";
import type { NodeDescriptor } from "../../registry/types";
import { HeaderIconButton } from "../HeaderIconButton";
import { EditableNodeHeaderLabel } from "../packages/editing/EditableNodeHeaderLabel";
import { NodeDeleteTool } from "./NodeDeleteTool";
import type { LoaderDataType } from "../../services/datasetCatalog/loaderProfile";
import type { NodeMark } from "../../utils/nodeRunStatus";
import { NodeIconTile } from "./NodeIconTile";
import { NodeRunControls, type NodeRunControlsProps } from "./NodeRunControls";
import type { HeaderFit } from "./useHeaderFit";

export interface NodeHeaderProps {
    /** The header's element, which `useHeaderFit` measures. */
    headerRef: (header: HTMLElement | null) => void;
    /** How it makes room for the name. */
    fit: HeaderFit;
    descriptor: Pick<NodeDescriptor, "category" | "icon" | "dataIconRefs"> | undefined;
    name: string;
    /** What the node is, whatever its name (`nodeTypeLine`), and the rest of it
     *  on hover (`nodeTypeTooltip`). */
    typeLine: string;
    typeTooltip: string;
    /** Play and the run's word; none before the node's editor is there to run. */
    run?: Omit<NodeRunControlsProps, "part">;
    /** Its result holds. */
    executed: boolean;
    /** How its last run went, which its icon says where the word has no room. */
    mark: NodeMark | null;
    /** The type of data it loads, of a node that loads some. */
    dataType?: LoaderDataType;
    /** Rename the node; absent where it keeps its name. */
    onRename?: (name: string) => void;
    /** The name is its field, which the pencil or the node's menu opens. */
    renaming: boolean;
    onRenaming: (renaming: boolean) => void;
    /** The node's pills (WAITING, DATASET, OUTPUT). */
    pills?: React.ReactNode;
    pinned: boolean;
    /** Where the editor's tabs go (`nodeHeaderSlot`). */
    tabSlotRef: (slot: HTMLElement | null) => void;
    /** Fold the node to its chip; absent where it keeps its size. */
    onMinimize?: () => void;
    menuOpen: boolean;
    /** Open the node's menu at its button, or close it. */
    onMenu: (button: HTMLElement) => void;
    onDelete: () => void;
    /** It takes no press: a suggestion nobody accepted. */
    inert?: boolean;
    keywordHighlighted?: boolean;
}

/**
 * A node's header, on the canvas and in a notebook cell alike: Play, the
 * node's icon, its pin, its name over what it is, its pills, and at the right
 * end the word for its last run.
 *
 * While the pointer is over the node, or the node is selected or holds the
 * focus, its tools take that word's place: the pencil after the name, and at the
 * end the editor's tabs, Minimize, the node's menu and, set apart, Delete node
 * (Node.css). What shows at rest stays where it is. So a name with nothing after
 * it runs on to the word, and the tools cut it as they show; one with a pill
 * after it stops where the tools leave it, or a press aimed at the pill would
 * land beside it.
 */
export function NodeHeader({
    headerRef,
    fit,
    descriptor,
    name,
    typeLine,
    typeTooltip,
    run,
    executed,
    mark,
    dataType,
    onRename,
    renaming,
    onRenaming,
    pills,
    pinned,
    tabSlotRef,
    onMinimize,
    menuOpen,
    onMenu,
    onDelete,
    inert = false,
    keywordHighlighted = false,
}: NodeHeaderProps) {
    const menuButton = React.useRef<HTMLButtonElement>(null);
    return (
        <div
            className="curio-node-header"
            ref={headerRef}
            data-curio-keeps-room={pills ? "true" : undefined}
            style={inert ? { pointerEvents: "none" } : undefined}
        >
            {run ? <NodeRunControls {...run} part="play" /> : null}
            <NodeIconTile
                descriptor={descriptor}
                tooltip={typeTooltip}
                // The word says the rest, and Play that it runs.
                mark={executed ? "done" : fit.bare && mark !== "running" ? mark : null}
                dataType={dataType}
            />
            {pinned ? (
                <span className="curio-node-pin" role="img" aria-label="Pinned to the dashboard" data-tooltip="Pinned to the dashboard">
                    <FontAwesomeIcon icon={faThumbtack} aria-hidden />
                </span>
            ) : null}
            <EditableNodeHeaderLabel
                displayLabel={name}
                typeLine={typeLine}
                typeTooltip={typeTooltip}
                editing={renaming}
                onEditingChange={onRenaming}
                onLabelCommit={(label) => onRename?.(label)}
                keywordHighlighted={keywordHighlighted}
            />
            {onRename && !fit.bare ? (
                <HeaderIconButton
                    icon={faPen}
                    className="curio-node-pencil"
                    title="Rename"
                    name={`Edit node title: ${name}`}
                    onActivate={() => onRenaming(true)}
                />
            ) : null}
            {pills}
            <span className="curio-node-end" data-curio-header-end="true">
                {fit.bare ? null : (
                    <span className="curio-node-status" data-curio-node-status-word="true">
                        {run ? <NodeRunControls {...run} part="status" /> : null}
                    </span>
                )}
                <span className="curio-node-tools">
                    <span ref={tabSlotRef} className="curio-node-tabs" hidden={fit.tabsInMenu} />
                    {onMinimize && !fit.tabsInMenu ? (
                        <HeaderIconButton icon={faMinus} title="Minimize" onActivate={onMinimize} />
                    ) : null}
                    <HeaderIconButton
                        ref={menuButton}
                        icon={faEllipsis}
                        title="Node menu"
                        aria-haspopup="menu"
                        aria-expanded={menuOpen}
                        onActivate={() => menuButton.current && onMenu(menuButton.current)}
                    />
                    {fit.bare ? null : <NodeDeleteTool onDelete={onDelete} />}
                </span>
            </span>
        </div>
    );
}
