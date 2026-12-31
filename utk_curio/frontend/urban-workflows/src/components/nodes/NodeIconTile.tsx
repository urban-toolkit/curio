import React, { useRef } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import type { IconDefinition } from "@fortawesome/fontawesome-svg-core";
import { faCheck, faClock, faExclamation, faSpinner, faXmark } from "@fortawesome/free-solid-svg-icons";
import { dataTypeVisual } from "../../constants/dataTypeVisuals";
import { NODE_CATEGORY_KEY } from "../../constants/nodeCategoryPalette";
import { useSized } from "../../providers/flow/canvasLevel";
import { resolveIconRef } from "../../registry/iconRegistry";
import type { NodeDescriptor } from "../../registry/types";
import type { LoaderDataType } from "../../services/datasetCatalog/loaderProfile";
import type { NodeMark } from "../../utils/nodeRunStatus";
import styles from "./NodeIconTile.module.css";

/** Each mark: its sign, and what it says on hover. */
const MARKS: Record<NodeMark, { icon: IconDefinition; says: string }> = {
    done: { icon: faCheck, says: "Executed" },
    running: { icon: faSpinner, says: "Running" },
    stale: { icon: faClock, says: "Stale" },
    error: { icon: faXmark, says: "Error" },
    package: { icon: faExclamation, says: "Needs a package" },
};

/** The sign of how a node's last run went: on the corner of its icon or, *alone*,
 *  before its name. */
export function NodeMarkSign({ mark, alone = false }: { mark: NodeMark; alone?: boolean }) {
    return (
        <span
            className={`${styles.mark} ${styles[`mark_${mark}`]} ${alone ? styles.markAlone : ""}`}
            data-curio-node-mark={mark}
            data-tooltip={MARKS[mark].says}
        >
            <FontAwesomeIcon icon={MARKS[mark].icon} spin={mark === "running"} aria-hidden />
        </span>
    );
}

interface NodeIconTileProps {
    descriptor: Pick<NodeDescriptor, "category" | "icon" | "dataIconRefs"> | undefined;
    tooltip?: string;
    mark?: NodeMark | null;
    /** The type of data a node that loads some loads. */
    dataType?: LoaderDataType;
    /** Sized by the text it stands beside, and marked apart from the header's. */
    inSummary?: boolean;
}

/** A folded node's icon, all it shows of itself while the canvas is zoomed out:
 *  it keeps one size on screen, past the edges of a chip that is lower. */
export function ChipIcon(props: NodeIconTileProps) {
    const box = useRef<HTMLSpanElement>(null);
    useSized(box);
    return (
        <span ref={box} className={styles.onChip}>
            <NodeIconTile {...props} />
        </span>
    );
}

/**
 * A node's icon on its category's tint: what says at a glance which node it is,
 * whatever somebody named it. The icon is the one its template's manifest
 * names, as in the palette it came from; none is named here
 * (manifestsNameNodeIcons.test.ts). A mark on the tile's corner says how its
 * last run went: a header marks a result that holds and says the rest in words,
 * and a summary, which can have room for the icon alone, marks them all. A badge
 * on another corner says which type of data a loader loads, by the icon its
 * manifest names for it (`dataIconRefs`).
 */
export function NodeIconTile({
    descriptor,
    tooltip,
    mark = null,
    dataType,
    inSummary = false,
}: NodeIconTileProps) {
    const key = descriptor ? NODE_CATEGORY_KEY[descriptor.category] : "package";
    const dataIconRef = dataType && descriptor?.dataIconRefs?.[dataType];
    return (
        <span
            className={`${styles.tile} ${styles[`tile_${key}`]} ${inSummary ? styles.tileInSummary : ""}`}
            {...{ [inSummary ? "data-curio-summary-icon" : "data-curio-node-icon"]: "true" }}
            data-tooltip={tooltip}
        >
            <FontAwesomeIcon icon={descriptor?.icon ?? resolveIconRef(null)} aria-hidden />
            {dataIconRef ? (
                <span className={styles.badge} data-curio-data-type={dataType} data-tooltip={dataTypeVisual(dataType)?.label}>
                    <FontAwesomeIcon icon={resolveIconRef(dataIconRef)} aria-hidden />
                </span>
            ) : null}
            {mark ? <NodeMarkSign mark={mark} /> : null}
        </span>
    );
}
