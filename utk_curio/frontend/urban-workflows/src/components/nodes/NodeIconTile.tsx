import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import type { IconDefinition } from "@fortawesome/fontawesome-svg-core";
import { faCheck, faClock, faExclamation, faSpinner, faXmark } from "@fortawesome/free-solid-svg-icons";
import { NODE_CATEGORY_KEY } from "../../constants/nodeCategoryPalette";
import { resolveIconRef } from "../../registry/iconRegistry";
import type { NodeDescriptor } from "../../registry/types";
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

/**
 * A node's icon on its category's tint: what says at a glance which node it is,
 * whatever somebody named it. The icon is the one its template's manifest
 * names, as in the palette it came from; none is named here
 * (manifestsNameNodeIcons.test.ts). A mark on the tile's corner says how its
 * last run went: a header marks a result that holds and says the rest in words,
 * and a summary, which can have room for the icon alone, marks them all.
 */
export function NodeIconTile({
    descriptor,
    tooltip,
    mark = null,
    inSummary = false,
}: {
    descriptor: Pick<NodeDescriptor, "category" | "icon"> | undefined;
    tooltip?: string;
    mark?: NodeMark | null;
    /** Sized by the text it stands beside, and marked apart from the header's. */
    inSummary?: boolean;
}) {
    const key = descriptor ? NODE_CATEGORY_KEY[descriptor.category] : "package";
    return (
        <span
            className={`${styles.tile} ${styles[`tile_${key}`]} ${inSummary ? styles.tileInSummary : ""}`}
            {...{ [inSummary ? "data-curio-summary-icon" : "data-curio-node-icon"]: "true" }}
            data-tooltip={tooltip}
        >
            <FontAwesomeIcon icon={descriptor?.icon ?? resolveIconRef(null)} aria-hidden />
            {mark ? (
                <span className={`${styles.mark} ${styles[`mark_${mark}`]}`} data-curio-node-mark={mark} data-tooltip={MARKS[mark].says}>
                    <FontAwesomeIcon icon={MARKS[mark].icon} spin={mark === "running"} aria-hidden />
                </span>
            ) : null}
        </span>
    );
}
