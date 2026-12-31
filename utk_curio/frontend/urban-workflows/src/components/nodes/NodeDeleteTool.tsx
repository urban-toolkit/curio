import React from "react";
import { faTrashCan } from "@fortawesome/free-solid-svg-icons";
import { HeaderIconButton } from "../HeaderIconButton";
import { useGraphEditGates } from "../../hook/useGraphEditGates";

/**
 * A node's Delete node tool: the red bin at the header's end, apart from the
 * other tools. Nodes are deleted where they are added and connected, on a
 * canvas the viewer edits (`graphEditGates`, the rule the Delete key follows):
 * a notebook cell has no such tool, nor does a node on a read-only canvas.
 */
export function NodeDeleteTool({ onDelete }: { onDelete: () => void }) {
    const graphEdits = useGraphEditGates();
    if (!graphEdits.delete) return null;
    return (
        <span className="curio-node-bin">
            <HeaderIconButton icon={faTrashCan} title="Delete node" onActivate={onDelete} />
        </span>
    );
}
