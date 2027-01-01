// Where a node's header holds the node editor's tab switchers, among the node's
// other tools, on the canvas and in a notebook cell alike, so the node has no
// row of tabs of its own. NodeContainer provides the element; NodeEditor renders
// its tabs into it through a portal, which keeps them inside the editor's
// Tab.Container. Null where there is no header (a dashboard tile).
import { createContext, useContext, type MutableRefObject } from "react";
import type { IconDefinition } from "@fortawesome/fontawesome-svg-core";

export const NodeHeaderSlotContext = createContext<HTMLElement | null>(null);

export const useNodeHeaderSlot = () => useContext(NodeHeaderSlotContext);

/** One of an editor's tabs, as its header or its menu shows it. */
export interface NodeEditorTab {
    key: string;
    word: string;
    icon: IconDefinition;
}

/** What a node's menu asks of its editor. */
export interface NodeEditorHandle {
    tabs: readonly NodeEditorTab[];
    showTab: (key: string) => void;
    /** Open the node's runs in the provenance drawer; null where its template
     *  offers none. */
    openProvenance: (() => void) | null;
}

export interface NodeHeaderTabs {
    /** The header shows the tabs as words, and not as icons. */
    words: boolean;
    /** Held by the editor while it is mounted, and read when the node's menu opens. */
    editor: MutableRefObject<NodeEditorHandle | null>;
    /** Told by the editor of the pane it shows, by its key. */
    shown: (tab: string) => void;
}

export const NodeHeaderTabsContext = createContext<NodeHeaderTabs | null>(null);

export const useNodeHeaderTabs = () => useContext(NodeHeaderTabsContext);
