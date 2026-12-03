// Run all: the canvas's rail draws it at its foot, and the notebook view, which
// has no rail, at the top right of its page. One button for both.
import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faBolt, faForwardStep, faStop } from "@fortawesome/free-solid-svg-icons";
import { useFlowContext } from "../../../providers/FlowProvider";
import type { TooltipSide } from "../../tooltip/tooltipPlacement";
import styles from "./ToolsMenu.module.css";

/** `tooltipSide`: where its tooltip opens. The rail asks for its right, as for
 *  its other buttons; the notebook view's page leaves it above, the default. */
export function RunAllButton({ tooltipSide }: { tooltipSide?: TooltipSide } = {}) {
    const {
        playAllNodes, isRunActive: browserRunActive, serverRunActive, cancelRun, autoRun, autoRunAvailable,
    } = useFlowContext();
    const isRunActive = browserRunActive || serverRunActive;
    // #845: a small bolt while the dataflow runs its stale nodes on its own.
    const autoRunOn = !!autoRun && !!autoRunAvailable;
    return (
        <div className={styles.playAllRow}>
            {/* One button, two states: while a run is in flight it cancels
                it. The guard used to be invisible, so the only sign a run
                was stuck was that clicks did nothing (#271). */}
            <button
                type="button"
                className={styles.playAllButton}
                data-run-active={isRunActive ? "true" : undefined}
                data-auto-run={autoRunOn ? "true" : undefined}
                onClick={isRunActive ? cancelRun : playAllNodes}
                data-tooltip={
                    isRunActive
                        ? "Cancel the run in progress"
                        : autoRunOn
                            ? "Run all nodes. Stale nodes also run on their own after a widget change."
                            : "Run all nodes"
                }
                data-tooltip-side={tooltipSide}
                aria-label={isRunActive ? "Cancel run" : "Run all nodes"}
            >
                <FontAwesomeIcon icon={isRunActive ? faStop : faForwardStep} />
                {autoRunOn ? <FontAwesomeIcon icon={faBolt} className={styles.autoRunBadge} /> : null}
            </button>
        </div>
    );
}
