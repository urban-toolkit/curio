import React, { useMemo, useSyncExternalStore } from "react";
import { Position, useEdges, useNodes, type Edge } from "reactflow";

import { useNotebookViewContext } from "../providers/flow/notebookViewContext";
import { useNodeCatalogDrawer } from "../providers/packages/NodeCatalogDrawerProvider";
import { isPackageRegistered, removedTypeMessage, subscribeToRegistry } from "../registry/nodeRegistry";
import { splitCanonicalNodeType } from "../registry/packageKeys";
import type { HandleDef } from "../registry/types";
import {
  isPackageRequest,
  openRequestsReview,
  requestCatalog,
  requestWaitText,
  useHeldEditorRequests,
  type EditorRequest,
} from "../services/editorRequests";
import { notebookCellBox } from "../utils/notebookLayout";
import { NodeHandles } from "./nodes/NodeHandles";

/**
 * What a node renders when the registry has no descriptor for its type.
 *
 * There are two reasons that happens and they used to look identical: the
 * registry has not caught up yet (transient, and the wait is right), or nothing
 * available provides this type (permanent, and waiting is pointless). Both
 * painted "Loading node…" with no timeout and no error, which is the whole of
 * what the Street-level computer vision example ever showed - three nodes
 * stuck on a spinner-less placeholder, indefinitely, for a package that was
 * never going to arrive (#233).
 *
 * The second case now says so and offers the install. Unless the package is
 * installed and only this type is gone from it, as a saved Compare Scenarios or
 * Merge Flow node is from Builtin (#1048): then there is nothing to install,
 * and the card says the package no longer has it, then what the package's
 * manifest says to use instead (its `removed`).
 *
 * A node of a package an invited editor of the dataflow asked its owner to add
 * (`editorRequests.ts`) waits for her review instead: on her canvas, where her
 * account does not hold the package yet, the card says who asks and opens her
 * review; on another editor's, it waits for her.
 *
 * Both cases render HANDLES, which is the other half of that report. React
 * Flow reads a node's ports out of the DOM; a placeholder with no
 * `.react-flow__handle` children has no port bounds, so `EdgeRenderer` logs
 * `error008` and returns `null` for every edge touching it. The edges existed
 * in state the whole time - they just had nowhere to attach. Handles are
 * derived from the edges themselves, so this works for any unresolved type,
 * not only the ones we know about. They are drawn as every node's are
 * (`nodes/NodeHandles`), so in the notebook view the card is a cell with its
 * dots on its right edge, as wide as the other cells.
 */

/** The package coordinate inside a canonical node type. */
export function packageIdFromNodeType(nodeType: unknown): string | null {
  if (typeof nodeType !== "string") return null;
  const slash = nodeType.indexOf("/");
  if (slash <= 0) return null;
  const packageId = nodeType.slice(0, slash);
  return packageId.includes(".") ? packageId : null;
}

/**
 * What a node whose type nothing provides says of itself, once the registry has
 * settled: its card's title, which names the type. It is also what the node
 * reports when a run asks it to run (`UniversalNode`), and a run on the server
 * fails such a node with the same words (`execution/run_plan.missing_type_message`).
 */
export function unresolvedNodeMessage(nodeType: string): string {
  return packageIdFromNodeType(nodeType)
    ? `No installed package provides ${nodeType}`
    : `Unrecognized node type: ${nodeType || "(empty)"}`;
}

/** A readable name for a package id: `curio.weather` -> `Weather`. */
export function packageDisplayName(packageId: string): string {
  const tail = packageId.split(".").pop() || packageId;
  return tail
    .split("-")
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

const SHELL: React.CSSProperties = {
  padding: "10px 12px",
  minWidth: 190,
  minHeight: 50,
  borderRadius: 6,
  fontSize: 11,
  fontFamily: "var(--curio-font-family)",
};

/** The pending request of a package the node of *nodeType* comes from, or one
 * that names the node *nodeId*: the package by its major when the type names
 * one, by its id alone when it does not. */
function waitedOn(
  requests: readonly EditorRequest[],
  nodeId: string,
  packageId: string | null,
  major: number | undefined,
): EditorRequest | undefined {
  return requests.find((request) => {
    if (!isPackageRequest(request)) return false;
    if (request.nodeIds.includes(nodeId)) return true;
    if (!packageId) return false;
    return major != null
      ? request.dirName === `${packageId}@${major}`
      : request.dirName.split("@")[0] === packageId;
  });
}

/** Each id as a handle on one side of the card, spread evenly down it. */
function handleColumn(ids: string[], type: "source" | "target", position: Position): HandleDef[] {
  // The exact geometry does not matter - what matters is that each handle
  // EXISTS in the DOM, so React Flow can measure a port for it and draw the
  // edge.
  return ids.map((id, index) => ({
    id,
    type,
    position,
    style: { top: `${((index + 1) / (ids.length + 1)) * 100}%` },
  }));
}

/** A handle for each port the node's edges name: inputs left, outputs right. */
function derivedHandles(nodeId: string, edges: readonly Edge[]): HandleDef[] {
  // Always offer the default pair, so an unconnected placeholder still shows
  // where its ports would be and can be wired up by hand.
  const targets = new Set<string>(["in"]);
  const sources = new Set<string>(["out"]);
  for (const edge of edges) {
    if (edge.target === nodeId) targets.add(edge.targetHandle || "in");
    if (edge.source === nodeId) sources.add(edge.sourceHandle || "out");
  }
  return [
    ...handleColumn([...targets], "target", Position.Left),
    ...handleColumn([...sources], "source", Position.Right),
  ];
}

export function UnresolvedNode({
  nodeId,
  nodeType,
  registryReady,
}: {
  nodeId: string;
  nodeType: string;
  registryReady: boolean;
}) {
  const edges = useEdges();
  const nodes = useNodes();
  const derived = useMemo(() => derivedHandles(nodeId, edges), [edges, nodeId]);
  const notebook = useNotebookViewContext();
  const { openNodeCatalogDrawer } = useNodeCatalogDrawer();
  const packageId = packageIdFromNodeType(nodeType);
  // Whether the account has this type's package (at the type's major, when it
  // names one), followed as the registry refreshes.
  const packageRegistered = useSyncExternalStore(
    subscribeToRegistry,
    () => packageId !== null
      && isPackageRegistered(packageId, splitCanonicalNodeType(nodeType)?.major),
    () => false,
  );
  const removedMessage = useSyncExternalStore(
    subscribeToRegistry,
    () => (packageId === null ? undefined : removedTypeMessage(nodeType)),
    () => undefined,
  );
  const { requests, viewer } = useHeldEditorRequests();
  const waiting = waitedOn(requests, nodeId, packageId, splitCanonicalNodeType(nodeType)?.major);

  const handles = (
    <NodeHandles
      nodeId={nodeId}
      data={undefined}
      handles={derived}
      isConnectable={false}
      notebookOn={notebook.on}
      edges={edges}
      nodes={nodes}
    />
  );
  // In the notebook view the card is a cell's box, its padding inside that width.
  const shell: React.CSSProperties = notebook.on
    ? { ...SHELL, ...notebookCellBox(derived, notebook.cellWidth), boxSizing: "border-box" }
    : SHELL;

  if (!registryReady) {
    // Still genuinely loading: the registry may yet name a package to blame.
    return (
      <div
        style={{
          ...shell,
          border: "1px dashed #b8b8b8",
          background: "#fafafa",
          color: "#64748b",
        }}
        data-tooltip={`Waiting on descriptor for ${nodeType}`}
      >
        {handles}
        <strong style={{ color: "#334155", fontSize: 12 }}>Loading node…</strong>
        <div style={{ marginTop: 4, opacity: 0.7 }}>{nodeType}</div>
      </div>
    );
  }

  if (!packageId) {
    // Terminal, not pending (#349). The registry has settled and this type
    // names no package: `packageIdFromNodeType` returns null for an empty or
    // non-string type and for a legacy plain-string one like "DATA_LOADING",
    // and no amount of waiting changes any of those. Showing "Loading node…"
    // for ever is the same dead end #233 fixed for installable packages, on a
    // node-type shape that fix did not recognise.
    //
    // Reachable outside tests: `dataflowImport.ts` deliberately skips per-node
    // type validation so older files still load, and `useCode.ts`'s loadTrill
    // pushes `node.type` straight onto the canvas unvalidated.
    //
    // Slate rather than the amber below, and no Install button: amber means
    // "one click fixes this", and here there is nothing to install - the type
    // itself is the problem.
    return (
      <div
        style={{
          ...shell,
          border: "1px dashed #94a3b8",
          background: "#f8fafc",
          color: "#475569",
        }}
        data-tooltip={unresolvedNodeMessage(nodeType)}
        data-testid="unrecognized-node"
      >
        {handles}
        <strong style={{ color: "#334155", fontSize: 12 }}>
          Unrecognized node type
        </strong>
        <div style={{ marginTop: 4 }}>
          {nodeType
            ? <>This dataflow asks for <strong>{nodeType}</strong>, which is not a
              node type Curio knows. It may come from an older or hand-edited file.</>
            : <>A node in this dataflow has no type. It may come from an older or
              hand-edited file.</>}
        </div>
      </div>
    );
  }

  const name = packageDisplayName(packageId);
  if (waiting && !packageRegistered) {
    // An editor's package, which the dataflow's owner has not reviewed yet:
    // amber, as a card one click helps, and that click opens her review.
    const owner = viewer === "owner";
    return (
      <div
        style={{
          ...shell,
          border: "1px dashed #d0a215",
          background: "#fffbeb",
          color: "#7a5c00",
        }}
        data-tooltip={unresolvedNodeMessage(nodeType)}
        data-testid="waiting-node"
        data-curio-waits-for-owner="true"
      >
        {handles}
        <strong style={{ color: "#7a5c00", fontSize: 12 }}>
          {owner ? "Waiting for your review" : "Waiting for the owner"}
        </strong>
        <div style={{ marginTop: 4 }}>{requestWaitText(waiting, viewer)}</div>
        {owner ? (
          <button
            type="button"
            className="nodrag"
            onClick={(event) => {
              event.stopPropagation();
              openRequestsReview(requestCatalog(waiting));
            }}
            style={{
              marginTop: 8,
              border: "1px solid #d0a215",
              borderRadius: 6,
              background: "#fff",
              color: "#7a5c00",
              fontFamily: "inherit",
              fontSize: 11,
              fontWeight: 700,
              padding: "4px 10px",
              cursor: "pointer",
            }}
          >
            Review…
          </button>
        ) : null}
      </div>
    );
  }
  if (packageRegistered) {
    // Terminal as well (#1048). The account has this package, since the
    // registry holds nodes of it, but not this type: the package dropped it.
    // Slate and no Install button, as above, since installing changes nothing.
    return (
      <div
        style={{
          ...shell,
          border: "1px dashed #94a3b8",
          background: "#f8fafc",
          color: "#475569",
        }}
        data-tooltip={unresolvedNodeMessage(nodeType) + (removedMessage ? `. ${removedMessage}` : "")}
        data-testid="removed-node-type"
      >
        {handles}
        <strong style={{ color: "#334155", fontSize: 12 }}>
          Removed node type
        </strong>
        <div style={{ marginTop: 4 }}>
          This dataflow asks for <strong>{nodeType}</strong>, which{" "}
          <strong>{name}</strong> no longer has. It may come from an older
          version of {name}.
        </div>
        {/* It wraps at the width the text above gives the card. */}
        {removedMessage
          ? <div style={{ marginTop: 4, width: 0, minWidth: "100%" }}>{removedMessage}</div>
          : null}
      </div>
    );
  }

  return (
    <div
      style={{
        ...shell,
        border: "1px dashed #d0a215",
        background: "#fffbeb",
        color: "#7a5c00",
      }}
      // The full coordinate, for anyone reading a bug report rather than the
      // screen.
      data-tooltip={unresolvedNodeMessage(nodeType)}
      data-testid="unresolved-node"
    >
      {handles}
      <strong style={{ color: "#7a5c00", fontSize: 12 }}>
        Missing node package
      </strong>
      <div style={{ marginTop: 4 }}>
        This node needs <strong>{name}</strong>, which is not available in this
        dataflow.
      </div>
      <button
        type="button"
        className="nodrag"
        onClick={(event) => {
          event.stopPropagation();
          // Land on the package rather than the whole catalog. Install is
          // deliberately the user's click: a package whose model runs on
          // Transformers pulls ~3 GB of torch, which is not something opening
          // a dataflow should start on its own.
          openNodeCatalogDrawer({ search: packageId });
        }}
        style={{
          marginTop: 8,
          border: "1px solid #d0a215",
          borderRadius: 6,
          background: "#fff",
          color: "#7a5c00",
          fontFamily: "inherit",
          fontSize: 11,
          fontWeight: 700,
          padding: "4px 10px",
          cursor: "pointer",
        }}
      >
        Install {name}…
      </button>
    </div>
  );
}

export default UnresolvedNode;
