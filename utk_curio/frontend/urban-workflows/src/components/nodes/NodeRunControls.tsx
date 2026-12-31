// A node's run controls: Play, which its header starts with, and the word for
// its last run, at the header's right. The same on the canvas and in a notebook
// cell. Save output is in the node's menu (NodeMenu).
import React from "react";
import { Spinner } from "react-bootstrap";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faCirclePlay } from "@fortawesome/free-solid-svg-icons";
import { ICodeData } from "../../types";
import { nodeStatusWord } from "../../utils/nodeRunStatus";
import { RUN_NODE_SHORTCUT_LABEL } from "../canvasKeyBindings";

export interface NodeRunControlsProps {
    /** Which control. */
    part: "play" | "status";
    disablePlay: boolean;
    /** The node runs: Play is a spinner. */
    isLoading: boolean;
    output?: ICodeData;
    /** The node's result is out of date. */
    stale?: boolean;
    /** *fresh*, a Shift+click: compute the node again though nothing changed. */
    onPlay: (fresh: boolean) => void;
    /** Play never runs the node's code here (`storedResultOnly` in
     *  registry/declaredNodes), so its tooltip offers no run of it. */
    storedResultOnly?: boolean;
}

/** Play's name, and its tooltip, which also says what Shift+click does. */
const PLAY_LABEL = `Run this node (${RUN_NODE_SHORTCUT_LABEL})`;
const PLAY_TOOLTIP = `${PLAY_LABEL}. Shift+click runs its code again though nothing changed.`;

export function NodeRunControls({
    part,
    disablePlay,
    isLoading,
    output,
    stale = false,
    onPlay,
    storedResultOnly = false,
}: NodeRunControlsProps) {
    if (part === "play") {
        if (disablePlay) return null;
        // One box for Play and the spinner, so a run moves nothing beside it.
        return (
            <span className="curio-node-play">
                {isLoading ? (
                    <Spinner
                        animation="border"
                        size="sm"
                        className="curio-node-play-spinner"
                        role="img"
                        aria-label="Running"
                        data-tooltip="Running"
                    />
                ) : (
                    <FontAwesomeIcon
                        className={"nowheel nodrag"}
                        icon={faCirclePlay}
                        // The shortcut is only useful if it
                        // is discoverable, and the play
                        // button is where someone looks for
                        // "how do I run this" (#223). The
                        // same words name the icon.
                        aria-label={PLAY_LABEL}
                        data-tooltip={storedResultOnly ? PLAY_LABEL : PLAY_TOOLTIP}
                        // A Shift+click also selects the page's text up to the pointer.
                        // Held back, it leaves a field the focus, and with it a value
                        // the node has not taken yet: the field lets go here.
                        onMouseDown={(event) => {
                            if (!event.shiftKey) return;
                            event.preventDefault();
                            (document.activeElement as HTMLElement | null)?.blur();
                        }}
                        onClick={(event) => onPlay(event.shiftKey)}
                    />
                )}
            </span>
        );
    }

    const said = nodeStatusWord(output, stale);
    return said ? <span className={`curio-node-status-${said.tone}`}>{said.text}</span> : null;
}
