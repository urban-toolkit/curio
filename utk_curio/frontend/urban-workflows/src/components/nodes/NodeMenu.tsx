import React from "react";
import { createPortal } from "react-dom";
import {
    faCircleInfo,
    faClockRotateLeft,
    faCube,
    faDatabase,
    faGear,
    faMinus,
    faPen,
    faPlay,
    faThumbtack,
    faTrashCan,
    faUpRightAndDownLeftFromCenter,
} from "@fortawesome/free-solid-svg-icons";
import { CardContextMenu, WINDOW_MARGIN, fitInside, type CardContextMenuItem } from "../catalog/CardContextMenu";
import type { NodeEditorTab } from "../editing/nodeHeaderSlot";
import { useNotebookViewContext } from "../../providers/flow/notebookViewContext";
import { getPaletteNodeTypes } from "../../registry/nodeRegistry";
import type { NodeDescriptor } from "../../registry/types";
import { paletteRowOf, useShowInPalette } from "./paletteRow";

/** What can be done to a node where it is: each row its menu has, or lacks. */
export interface NodeMenuRows {
    /** The node's type, as its template names it. */
    type: string;
    run: boolean;
    /** It is running: a run and what it saves are settled. */
    running: boolean;
    rename: boolean;
    settings: boolean;
    about: boolean;
    /** The palette that lists its type, by name; null where none does. */
    listedIn: string | null;
    provenance: boolean;
    /** Whether its output is saved; null for a node with none of its own to save. */
    savesOutput: boolean | null;
    pinned: boolean;
    /** The editor's tabs, when its header has no room for them. */
    tabs: readonly NodeEditorTab[];
    /** What folding it does now; null where a node keeps its size. */
    fold: "Minimize" | "Open" | null;
    delete: boolean;
}

/** The rows of a node's menu, in order. A tab's id is `tab:<key>`. */
export function nodeMenuItems(node: NodeMenuRows): CardContextMenuItem[] {
    return [
        ...(node.run ? [{ id: "run", label: "Run this node", icon: faPlay, disabled: node.running }] : []),
        ...(node.rename ? [{ id: "rename", label: "Rename", icon: faPen }] : []),
        ...(node.settings ? [{ id: "settings", label: "Node settings", icon: faGear }] : []),
        ...(node.about ? [{ id: "about", label: `About ${node.type}`, icon: faCircleInfo }] : []),
        ...(node.listedIn ? [{ id: "reveal", label: `Show in ${node.listedIn}`, icon: faCube }] : []),
        ...(node.provenance ? [{ id: "provenance", label: "Provenance", icon: faClockRotateLeft }] : []),
        ...(node.savesOutput !== null
            ? [{ id: "save", label: "Save output", icon: faDatabase, checked: node.savesOutput, disabled: node.running }]
            : []),
        { id: "pin", label: "Pin to dashboard", icon: faThumbtack, checked: node.pinned },
        ...node.tabs.map(({ key, word, icon }) => ({ id: `tab:${key}`, label: `Show ${word.toLowerCase()}`, icon })),
        ...(node.fold
            ? [{ id: "fold", label: node.fold, icon: node.fold === "Open" ? faUpRightAndDownLeftFromCenter : faMinus }]
            : []),
        ...(node.delete
            ? [{ id: "delete", label: "Delete node", icon: faTrashCan, destructive: true, apart: true }]
            : []),
    ];
}

/** Where a node's menu was asked for: at its button, whose right edge it shares, or at the pointer. */
export type NodeMenuAt = { opener: HTMLElement } | { x: number };

type Box = Pick<DOMRect, "left" | "top" | "right">;

/** Room between a menu and its node. */
const ABOVE_PX = 4;
const BESIDE_PX = 6;

/**
 * Where a node's menu of *size* goes: above the node, so it never lies over
 * the node's own map or chart, its right edge at *right* or its left one at
 * *x*. A node too near the window's top has it beside it, on the side with
 * room for it.
 */
export function placeNodeMenu(
    size: { width: number; height: number },
    node: Box,
    at: { right: number } | { x: number },
    view: { width: number; height: number },
): { left: number; top: number } {
    const top = node.top - size.height - ABOVE_PX;
    if (top >= WINDOW_MARGIN) {
        const left = "x" in at ? at.x : at.right - size.width;
        return { left: Math.max(WINDOW_MARGIN, fitInside(left, size.width, view.width)), top };
    }
    const right = node.right + BESIDE_PX;
    const beside = right + size.width <= view.width - WINDOW_MARGIN ? right : node.left - size.width - BESIDE_PX;
    return {
        left: Math.max(WINDOW_MARGIN, fitInside(beside, size.width, view.width)),
        top: fitInside(Math.max(WINDOW_MARGIN, node.top), size.height, view.height),
    };
}

/** React hands what happens in a portal to the parents of the component that
 *  opened it: here the node, which a click selects, an arrow key moves and the
 *  focus locks for everyone else in the room. A key that comes up goes on: React
 *  Flow, which saw it go down before the menu was there, waits for it. */
const stop = (event: React.SyntheticEvent) => event.stopPropagation();
const KEPT_FROM_THE_NODE = {
    onClick: stop,
    onDoubleClick: stop,
    onContextMenu: stop,
    onPointerDown: stop,
    onPointerUp: stop,
    onMouseDown: stop,
    onMouseUp: stop,
    onKeyDown: stop,
    onFocus: stop,
    onBlur: stop,
};

/**
 * A node's menu: what can be done to it, in words, from "..." in its header or
 * a right-click where a press would drag it. On the page's body, so it has one
 * size at any zoom of the canvas.
 */
export function NodeMenu({
    node,
    at,
    descriptor,
    rows,
    onSelect,
    onDismiss,
}: {
    /** The node's card, or its chip. */
    node: HTMLElement;
    at: NodeMenuAt;
    descriptor: NodeDescriptor | undefined;
    /** Its rows but the one that shows its type in a palette, which this asks of the tool rail. */
    rows: Omit<NodeMenuRows, "listedIn">;
    onSelect: (id: string) => void;
    onDismiss: () => void;
}) {
    const opener = "opener" in at ? at.opener : null;
    // The palettes list the types this dataflow has here: not those of a
    // package only its owner has. The notebook view has no palettes.
    const { on: notebookOn } = useNotebookViewContext();
    const listed = !notebookOn && getPaletteNodeTypes().some((one) => one.id === descriptor?.id);
    const listedIn = listed ? paletteRowOf(descriptor)?.name ?? null : null;
    const showInPalette = useShowInPalette();
    return createPortal(
        <div className="curio-node-menu" {...KEPT_FROM_THE_NODE}>
            <CardContextMenu
                x={0}
                y={0}
                place={(size) =>
                    placeNodeMenu(
                        size,
                        node.getBoundingClientRect(),
                        "opener" in at ? { right: at.opener.getBoundingClientRect().right } : at,
                        { width: window.innerWidth, height: window.innerHeight },
                    )
                }
                ariaLabel="Node menu"
                // Over a drawer that stays open beside the canvas.
                layer="overlay"
                items={nodeMenuItems({ ...rows, listedIn })}
                onSelect={(id) => (id === "reveal" ? showInPalette(descriptor) : onSelect(id))}
                onDismiss={onDismiss}
                opener={opener}
            />
        </div>,
        document.body,
    );
}
