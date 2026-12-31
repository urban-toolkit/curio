import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faCheck } from "@fortawesome/free-solid-svg-icons";
import { NODE_CATEGORY_KEY } from "../../constants/nodeCategoryPalette";
import { resolveIconRef } from "../../registry/iconRegistry";
import type { NodeDescriptor } from "../../registry/types";
import styles from "./NodeIconTile.module.css";

/**
 * A node's icon on its category's tint: what says at a glance which node it is,
 * whatever somebody named it. The icon is the one its template's manifest
 * names, as in the palette it came from; none is named here
 * (manifestsNameNodeIcons.test.ts). A node whose result holds has a check on
 * the tile's corner.
 */
export function NodeIconTile({
    descriptor,
    tooltip,
    executed = false,
}: {
    descriptor: Pick<NodeDescriptor, "category" | "icon"> | undefined;
    tooltip?: string;
    executed?: boolean;
}) {
    const key = descriptor ? NODE_CATEGORY_KEY[descriptor.category] : "package";
    return (
        <span className={`${styles.tile} ${styles[`tile_${key}`]}`} data-curio-node-icon="true" data-tooltip={tooltip}>
            <FontAwesomeIcon icon={descriptor?.icon ?? resolveIconRef(null)} aria-hidden />
            {executed ? (
                <span className={styles.executed} data-tooltip="Executed">
                    <FontAwesomeIcon icon={faCheck} aria-hidden />
                </span>
            ) : null}
        </span>
    );
}
