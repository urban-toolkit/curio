import React, { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { Position, useEdges, useNodes, type Edge } from "reactflow";

import { useCollab } from "../providers/CollaborationProvider";
import { useFlowContext } from "../providers/FlowProvider";
import { canvasRole } from "../providers/collab/participants";
import { useNotebookViewContext } from "../providers/flow/notebookViewContext";
import { useModelCatalogDrawer } from "../providers/modelCatalog";
import { useNodeCatalogDrawer } from "../providers/packages/NodeCatalogDrawerProvider";
import { isBeingInstalled, subscribeToInstalling } from "../registry/installingPackages";
import { registeredPackage, subscribeToRegistry } from "../registry/nodeRegistry";
import { BUILTIN_PACKAGE_ID, isPackageDir, splitCanonicalNodeType } from "../registry/packageKeys";
import type { HandleDef } from "../registry/types";
import {
  isPackageRequest,
  openRequestsReview,
  requestCatalog,
  requestWaitText,
  useHeldEditorRequests,
  type EditorRequest,
} from "../services/editorRequests";
import { guestAddRefusal, isModelPackage, isNewerPackageVersion, packagesApi } from "../services/packages";
import type { PackagePayload } from "../services/packages";
import { isStandaloneDashboard } from "../standalone/dashboardPayload";
import { notebookCellBox } from "../utils/notebookLayout";
import { useHostedGuest } from "./apiSettings/useHostedGuest";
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
 * The second case says what is missing, with a button only where it helps:
 *
 * - The account has no copy of the package. While Curio installs it by itself,
 *   as it does when its dataflow opens (`registry/installingPackages`), the
 *   card says that. Install opens the catalog on the package when the shared
 *   catalog has the type, for whoever can bring the package here: the
 *   dataflow's owner, or an invited editor, whose Add asks the owner. When the
 *   catalog lacks it too, the card says that neither has it.
 * - The account's copy is too old for the type, and the shared catalog has a
 *   version that holds it: Update opens the catalog on it.
 * - The type names no package (#349), or its package is there and has no such
 *   type (#1048): there is nothing to install or to update.
 *
 * A node of a package an invited editor of the dataflow asked its owner to add
 * (`editorRequests.ts`) waits for her review instead: on her canvas, where her
 * account does not hold the package yet, the card says who asks and opens her
 * review; on another editor's, it waits for her.
 *
 * Every card renders HANDLES, which is the other half of that report. React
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
  // On one line, a card's longer sentences would run over the nodes beside it.
  maxWidth: 440,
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
    return packageId !== null && isPackageDir(request.dirName, packageId, major);
  });
}

/** The shared catalog's packages, read once for the cards that ask together;
 *  null when they cannot be read. */
let catalogRead: Promise<PackagePayload[] | null> | null = null;
function sharedCatalog(): Promise<PackagePayload[] | null> {
  catalogRead ??= packagesApi.catalog()
    .then(({ packages }) => packages ?? [], () => null)
    .finally(() => { catalogRead = null; });
  return catalogRead;
}

/**
 * The shared catalog's packages, asked for *question* and again each time it
 * changes; a null one asks nothing. Undefined until they are read, null when
 * they cannot be. A registry refresh takes a card's question away and gives it
 * back: the last answer to it stands meanwhile, so no button blinks.
 */
function useSharedCatalog(question: string | null): PackagePayload[] | null | undefined {
  const [answer, setAnswer] = useState<{ to: string; packages: PackagePayload[] | null }>();
  useEffect(() => {
    if (question === null) return undefined;
    let left = false;
    void sharedCatalog().then((packages) => {
      if (!left) setAnswer({ to: question, packages });
    });
    return () => { left = true; };
  }, [question]);
  return answer !== undefined && answer.to === question ? answer.packages : undefined;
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
  const { openModelCatalogDrawer } = useModelCatalogDrawer();
  const packageId = packageIdFromNodeType(nodeType);
  const major = splitCanonicalNodeType(nodeType)?.major;
  // This type's package as the account has it (at the type's major, when it
  // names one), followed as the registry refreshes.
  const held = useSyncExternalStore(
    subscribeToRegistry,
    () => (packageId === null ? undefined : registeredPackage(packageId, major)),
    () => undefined,
  );
  const installing = useSyncExternalStore(
    subscribeToInstalling,
    () => packageId !== null && isBeingInstalled(packageId, major),
    () => false,
  ) && !held;
  const { requests, viewer } = useHeldEditorRequests();
  const waiting = waitedOn(requests, nodeId, packageId, major);
  const { viewerMode, packages } = useFlowContext();
  const role = canvasRole(viewerMode, useCollab());
  const hostedGuest = useHostedGuest();
  // A page served with its data, a dashboard's or the canvas it goes on to,
  // draws the packages it was served with until it is loaded again: one brought
  // to the account would not reach its nodes.
  const servedAlone = isStandaloneDashboard();
  // Who brings a package to this dataflow: its owner, and an invited editor,
  // whose Add asks the owner, which it has no use for once the dataflow lists
  // the package. A hosted guest owns the dataflow it works on and adds nothing
  // to it, so its card says that in place of the button.
  const bringsIt = packageId !== null && !servedAlone && (role === "owner"
    || (role === "editor" && !packages.some((dirName) => isPackageDir(dirName, packageId, major))));
  // The shared catalog is asked only when its answer changes what the card
  // offers: an update of the account's own copy, or a package to bring.
  const asks = registryReady && !servedAlone && (held ? !held.ownersCopy : bringsIt && !waiting);
  const catalog = useSharedCatalog(asks ? `${nodeType} ${held?.version ?? ""}` : null);
  // The package as the shared catalog lists it with this type: one the account
  // lacks, or a newer version than its copy.
  const offered = catalog?.find((pkg) =>
    (!held || isNewerPackageVersion(pkg.version, held.version))
    && pkg.templates.some(({ id }) =>
      id === nodeType || splitCanonicalNodeType(id)?.unversioned === nodeType));
  const name = packageDisplayName(packageId ?? "");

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
    ? { ...SHELL, maxWidth: "none", ...notebookCellBox(derived, notebook.cellWidth), boxSizing: "border-box" }
    : SHELL;

  /** The card of a node that waits on a package, amber: what it says, and the
   *  click that brings the package, when one does. */
  const amberCard = (
    title: string,
    text: React.ReactNode,
    help: { label: string; onClick: () => void } | null,
    marks: Record<`data-${string}`, string>,
  ) => (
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
      {...marks}
    >
      {handles}
      <strong style={{ color: "#7a5c00", fontSize: 12 }}>{title}</strong>
      <div style={{ marginTop: 4 }}>{text}</div>
      {help ? (
        <button
          type="button"
          className="nodrag"
          onClick={(event) => {
            event.stopPropagation();
            help.onClick();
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
          {help.label}
        </button>
      ) : null}
    </div>
  );
  // Land on the package rather than the whole catalog: the Model Catalog, for a
  // model's. The install or the update is deliberately the user's click there,
  // after a review of what the package brings: one whose model runs on
  // Transformers pulls ~3 GB of torch. A listing that could not be read for the
  // card is read again here, since it says which of the two has the package.
  const openCatalogOn = async (search: string) => {
    const listed = offered ?? (await sharedCatalog())?.find((pkg) => pkg.packageId === search);
    (listed && isModelPackage(listed) ? openModelCatalogDrawer : openNodeCatalogDrawer)({ search });
  };

  if (!registryReady || installing) {
    // Still on its way: the registry may yet name a package to blame, or Curio
    // is installing the one that has the type.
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
        <strong style={{ color: "#334155", fontSize: 12 }}>
          {installing ? `Installing ${name}…` : "Loading node…"}
        </strong>
        <div style={{ marginTop: 4, opacity: 0.7 }}>{nodeType}</div>
      </div>
    );
  }

  if (held && offered) {
    return amberCard(
      "Outdated node package",
      <>This node needs a newer version of <strong>{offered.name}</strong> than
        the one in your account.</>,
      { label: `Update ${offered.name}…`, onClick: () => void openCatalogOn(offered.packageId) },
      { "data-testid": "unresolved-node" },
    );
  }

  if (!packageId || held) {
    // Terminal, not pending (#349). The registry has settled and this type
    // names no package: `packageIdFromNodeType` returns null for an empty or
    // non-string type and for a legacy plain-string one like "DATA_LOADING",
    // and no amount of waiting changes any of those. Showing "Loading node…"
    // for ever is the same dead end #233 fixed for installable packages, on a
    // node-type shape that fix did not recognise. Or the account has the
    // package the type names, since the registry holds nodes of it, and it has
    // no such type (#1048), nor does a newer version in the shared catalog. The
    // dataflow may come from a Curio whose catalog has one, so the card names
    // the version there is.
    //
    // Reachable outside tests: `dataflowImport.ts` deliberately skips per-node
    // type validation so older files still load, and `useCode.ts`'s loadTrill
    // pushes `node.type` straight onto the canvas unvalidated.
    //
    // Slate rather than the amber, and no button: amber is a node whose package
    // the account is without, or too old for it, and here no package helps -
    // the type itself is the problem.
    const lacking = held && held.packageId !== BUILTIN_PACKAGE_ID
      ? `${held.name || packageDisplayName(held.packageId)} ${held.version}`
      : null;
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
          {!nodeType
            ? <>A node in this dataflow has no type. It may come from an older or
              hand-edited file.</>
            : lacking
              ? <>This dataflow asks for <strong>{nodeType}</strong>, which {lacking} does
                not have. It may come from a newer version of the package, or from
                an older or hand-edited file.</>
              : <>This dataflow asks for <strong>{nodeType}</strong>, which is not a
                node type Curio knows. It may come from an older or hand-edited file.</>}
        </div>
      </div>
    );
  }

  if (waiting) {
    // An editor's package, which the dataflow's owner has not reviewed yet:
    // the click opens her review.
    const owner = viewer === "owner";
    return amberCard(
      owner ? "Waiting for your review" : "Waiting for the owner",
      requestWaitText(waiting, viewer),
      owner ? { label: "Review…", onClick: () => openRequestsReview(requestCatalog(waiting)) } : null,
      { "data-testid": "waiting-node", "data-curio-waits-for-owner": "true" },
    );
  }

  return amberCard(
    "Missing node package",
    catalog && !offered ? (
      <>This node needs a version of <strong>{name}</strong> that neither your account nor the
        catalog has.{hostedGuest ? null : " If you have its package file, import it in the Node Catalog."}</>
    ) : (
      <>This node needs <strong>{name}</strong>, which is not available in this
        dataflow.{bringsIt && hostedGuest ? ` ${guestAddRefusal(name)}` : null}</>
    ),
    // No button until the shared catalog is read, since it may not list the
    // package. When it cannot be read, by the click either, the button opens
    // the Node Catalog, which says so.
    bringsIt && !hostedGuest && (offered || catalog === null)
      ? { label: `Install ${name}…`, onClick: () => void openCatalogOn(packageId) }
      : null,
    { "data-testid": "unresolved-node" },
  );
}

export default UnresolvedNode;
