import React, { useEffect, useId, useRef, useState } from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faChevronDown, faChevronUp } from "@fortawesome/free-solid-svg-icons";
import type { AgentChangePart, AgentPlanTypedNode } from "../../../services/agents";
import styles from "./AgentReviewCard.module.css";
import { TitleFrom } from "./TitleFrom";
import { NetworkFixes } from "./reviewCard/NetworkFixes";
import { NetworkSave } from "./reviewCard/NetworkSave";
import { PlanDetails } from "./reviewCard/PlanDetails";
import { PlanNodesList, type NodeChat } from "./reviewCard/PlanNodesList";
import type { RowSources } from "./reviewCard/PlanNodeRow";
import { PlanSummary } from "./reviewCard/PlanSummary";
import { PlanUndoQuestion } from "./reviewCard/PlanUndoQuestion";
import { CodePreview } from "./reviewCard/CodePreview";
import { SourceLine } from "./reviewCard/SourceLine";
import { ValidationBlock } from "./reviewCard/ValidationBlock";
import { planUndoKeptLine } from "./reviewCard/planUndoText";
import { changeTitle, type PlanNodeReviewState } from "./reviewCard/reviewCardText";

/** What a plan's Undo takes back, on its tooltip. */
export const PLAN_UNDO_HINT = "Takes the plan back";

/** How the line of what a plan left undone starts, among its card's lines
 * (`plans.py`'s `left_undone`). */
const LEFT_UNDONE = "Left undone: ";
export const PLAN_UNDO_GOAL_HINT = "Takes the plan back, and the goal it set";

/** What an Undo's answer asks about first: the plan's nodes people typed
 * into, when nothing was undone (`plans._undo_plan`); else null. */
function askedAbout(answer: unknown): AgentPlanTypedNode[] | null {
  const said = answer as { status?: string; typed?: AgentPlanTypedNode[] } | null | undefined;
  return said?.status === "applied" && Array.isArray(said.typed) && said.typed.length > 0 ? said.typed : null;
}

/**
 * The card of a change an agent made to the dataflow (`proposals/changes.py`):
 * it landed at once, for everyone, as a person's edit does, so the card says
 * what it did and offers its Undo, a person's own change. Undo puts back what
 * the change replaced, by kind: a node's code gets its code before, a new node
 * goes with its connections, settings get their old values, a plan puts back
 * the dataflow before it. When someone changed it after, Undo is refused and
 * the card says who; nothing was undone. The chat keeps that reason for the
 * card (`refusal`), so the card says it though a read of the chat draws it
 * anew, until the user acts on it again. Either says it only while the card
 * holds the status it was refused on: undone by someone else since, it has
 * nothing to say. The code is model output: it renders as inert plain text
 * (REQ-SEC-002), never markup. Its title says what it did, to the node its
 * header names: "Replaced the code of CPL branches", "Changed the settings
 * of Pools", "Added a Python Computation node". No chip names its kind; its
 * accessible name keeps the change's own summary, which the agents read. A
 * change a package's tool made is drawn as any of its kind, under the title the
 * tool gives, and names the package under it.
 *
 * A node's code or new node shows, each on one line, its source and its
 * check, Verification holding every round and its code, then its code's
 * first lines with Show all. A settings change shows each setting in its
 * node's words. A new node's card says in a line what it arrived connected
 * to, "Connected to Load parks"; its kind and id are run details. A view's
 * selection, "Selected 20 buildings in Building heights", shows its lines:
 * the values it picked and the source it picked them from, and why. The fixes
 * of a network of lines, "7 fixes in Sidewalk network, fixed", show a row
 * each, with an Undo of its own (`NetworkFixes`), and the Save output of the
 * node that holds them, turned on, whose Data Catalog keeps the network and
 * when (`NetworkSave`), until it is undone. Their lines are the agents'.
 *
 * A plan's card, "Plan: 3 nodes, 2 connections", lists its nodes, one row
 * each with its state, its Solve while it can run and its Run once built
 * (Build & validate fills them in order); what it removed, and what it left
 * undone or did not save. Its Details hold the goal it set, its checks, each
 * node's kind and what it reads and writes, its connections and its
 * scenarios.
 *
 * When a plan's nodes hold lines people typed into them after it landed,
 * its Undo asks first: the server undoes nothing and names who typed where,
 * and the card asks in its Undo's place, naming them (`PlanUndoQuestion`).
 * Undo anyway asks the server again to undo it all the same; Keep, the
 * default, closes the question. Undone so, the card says what was typed is
 * kept in Provenance, in the version before the Undo. A plan's card that
 * holds no plan of its own (`part.plan`) draws its lines and its Undo, and
 * asks and says so the same, under its Undo.
 */
export const AgentChangeCard: React.FC<{
  part: AgentChangePart;
  /** Tint class carrying the agent's category color for the accent dot. */
  tintClassName?: string;
  /** Undo the change; omitted, the card offers none. With *anyway*, a plan
   * people typed into is undone all the same. Its answer says when the Undo
   * asks first (`AgentUndoResult`'s `typed`). With *fix*, one fix of a
   * network of lines goes, by its number. */
  onUndo?: (changeId: string, anyway?: boolean, fix?: number) => Promise<unknown>;
  /** The viewer's account: among who typed into a plan's nodes, "you", and
   * the owner or not of the Data Catalog that keeps a network. */
  viewerAccount?: string | null;
  /** Why the server refused the card's last Undo, as the chat keeps it
   * until the user acts on the card again: said in place of the card's own
   * record of it, which a card drawn anew no longer holds. */
  refusal?: string | null;
  /** Why the fix of that number, of a network of lines, was not undone, as
   * the chat keeps it too. */
  refusalOfFix?: (n: number) => string | null;
  /** A plan's rows: the attachment's ledger of the plan this card is. */
  planNodeState?: PlanNodeReviewState;
  onSolvePlanNode?: (ref: string, onLine?: (line: string) => void) => Promise<void>;
  onRunPlanNode?: (ref: string, onLine?: (line: string) => void) => Promise<void>;
  onOpenAgentChat?: (attachmentId: string) => void;
  delegateExists?: (attachmentId: string) => boolean;
  agentNameOf?: (attachmentId: string) => string | null;
  /** A plan node's own agent, whose chat its row's name opens. */
  nodeChatOf?: (nodeId: string) => NodeChat | null;
  /** Where a plan node that waits for the person's pick finds its sources,
   * which its row goes to. */
  sourcesOf?: (nodeId: string, wait?: "pick" | "search") => RowSources | null;
  /** The name the header of the change's node shows, null when the node is
   * not on the canvas. */
  nodeName?: string | null;
  /** The viewer shows run details: a new node's kind and id. */
  runDetails?: boolean;
}> = ({
  part,
  tintClassName,
  onUndo,
  viewerAccount = null,
  refusal = null,
  refusalOfFix,
  planNodeState,
  onSolvePlanNode,
  onRunPlanNode,
  onOpenAgentChat,
  delegateExists,
  agentNameOf,
  nodeChatOf,
  sourcesOf,
  nodeName = null,
  runDetails = false,
}) => {
  const [busy, setBusy] = useState(false);
  // Why the card's own last Undo was refused, with the status it was refused
  // on: once the card's status moves on, the reason goes.
  const [error, setError] = useState<{ why: string; on: string } | null>(null);
  const own = error && error.on === part.status ? error.why : null;
  const said = busy ? null : refusal ?? own;
  const [detailsOpen, setDetailsOpen] = useState(false);
  const detailsId = useId();
  // Who typed where, while the card asks before its Undo goes ahead.
  const [asking, setAsking] = useState<AgentPlanTypedNode[] | null>(null);
  // Keep gives the focus back to the Undo it stood in place of.
  const undoButton = useRef<HTMLButtonElement>(null);
  const [kept, setKept] = useState(false);
  useEffect(() => {
    if (!kept) return;
    setKept(false);
    undoButton.current?.focus();
  }, [kept]);

  const undo = async (anyway = false) => {
    if (!onUndo || busy) return;
    const on = part.status;
    setBusy(true);
    setError(null);
    try {
      const answer = anyway ? await onUndo(part.changeId, true) : await onUndo(part.changeId);
      // Asked first: nothing was undone, and the card asks in its Undo's place.
      setAsking(anyway ? null : askedAbout(answer));
    } catch (e) {
      // Refused: the server says who changed it after; nothing was undone.
      setAsking(null);
      setError({ why: e instanceof Error ? e.message : "Undo failed; nothing was undone.", on });
    } finally {
      setBusy(false);
    }
  };

  const isPlan = part.kind === "plan" && Boolean(part.plan);
  const undone = part.status === "undone";
  const undoControl = undone ? (
    <div className={styles.outcome}>Undone</div>
  ) : onUndo && !asking ? (
    <button
      ref={undoButton}
      type="button"
      className={styles.dismiss}
      disabled={busy}
      data-tooltip={isPlan ? (part.goalSet ? PLAN_UNDO_GOAL_HINT : PLAN_UNDO_HINT) : undefined}
      onClick={() => void undo()}
    >
      {busy ? "Undoing…" : "Undo"}
    </button>
  ) : null;
  // A network's change: its fixes, whose rows hold their own Undos, or its
  // node's Save output.
  const network = part.kind === "network" ? part.network : undefined;
  const fixes = network && "fixes" in network ? network : null;
  const save = network && "save" in network ? network.save : null;
  // The card's lines: a settings change's each setting, in its node's words.
  // A code change's line names its node, as its title does; of a new node's,
  // what it arrived connected to shows, and its kind and id are run details;
  // a network's are for the agents.
  const lines =
    part.kind === "settings"
      ? part.settingLines ?? (part.lines ?? []).slice(1)
      : part.kind === "node" && part.connectedTo
        ? [part.connectedTo]
        : part.kind === "content" || part.kind === "node" || part.kind === "network"
          ? []
          : part.lines ?? [];
  // What the plan left undone stays in view: the card's own word, or, on a
  // card stored before it had one, its line among those the agents read.
  const leftUndone = isPlan
    ? part.leftUndone ?? (part.lines ?? []).find((line) => line.startsWith(LEFT_UNDONE)) ?? null
    : null;
  // The scenarios the plan could not save stay in view.
  const unsaved = isPlan
    ? (part.plan?.scenarios ?? [])
        .filter((_, index) => planNodeState?.scenarioStates?.[String(index)] === "refused")
        .map((scenario) => scenario.name)
    : [];
  // A plan's Undo that asks, in the Undo's place, and what its Undo anyway
  // kept: on a plan's card that holds no plan of its own too.
  const question =
    asking && !undone ? (
      <PlanUndoQuestion
        typed={asking}
        viewerAccount={viewerAccount}
        busy={busy}
        onUndoAnyway={() => void undo(true)}
        onKeep={() => {
          setAsking(null);
          setKept(true);
        }}
      />
    ) : null;
  const keptLine =
    undone && part.typed?.length ? (
      <div className={styles.planUndoKept}>{planUndoKeptLine(part.typed, viewerAccount)}</div>
    ) : null;
  return (
    <div className={styles.card} role="group" aria-label={`Change: ${part.summary}`} data-change-status={part.status}>
      <div className={`${styles.header} ${part.package ? styles.headerFrom : ""} ${tintClassName ?? ""}`}>
        <span className={styles.accentDot} aria-hidden="true" />
        {part.package ? (
          <TitleFrom title={changeTitle(part, nodeName)} packageName={part.package} />
        ) : (
          <span>{changeTitle(part, nodeName)}</span>
        )}
      </div>
      {isPlan ? (
        <>
          <PlanSummary part={part} />
          {leftUndone ? <div className={styles.planWarning}>{leftUndone}</div> : null}
          {unsaved.length ? <div className={styles.planWarning}>{`Not saved ✗: ${unsaved.join(", ")}`}</div> : null}
          {!undone ? (
            <PlanNodesList
              part={part}
              planNodeState={planNodeState}
              onSolvePlanNode={planNodeState ? onSolvePlanNode : undefined}
              onRunPlanNode={planNodeState ? onRunPlanNode : undefined}
              onOpenAgentChat={onOpenAgentChat}
              delegateExists={delegateExists}
              agentNameOf={agentNameOf}
              nodeChatOf={nodeChatOf}
              sourcesOf={planNodeState ? sourcesOf : undefined}
            />
          ) : null}
          <div className={styles.planFoot}>
            <button
              type="button"
              className={styles.planDetailsToggle}
              aria-expanded={detailsOpen}
              aria-controls={detailsOpen ? detailsId : undefined}
              onClick={() => setDetailsOpen((open) => !open)}
            >
              Details
              <FontAwesomeIcon icon={detailsOpen ? faChevronUp : faChevronDown} aria-hidden="true" />
            </button>
            <span className={styles.planNodeSpacer} />
            {undoControl}
          </div>
          {question}
          {keptLine}
          {detailsOpen ? <PlanDetails id={detailsId} part={part} planNodeState={planNodeState} /> : null}
        </>
      ) : fixes ? (
        <NetworkFixes
          changeId={part.changeId}
          network={fixes}
          undone={undone}
          onUndo={onUndo}
          refusalOfFix={refusalOfFix}
        />
      ) : (
        <>
          {save && !undone ? <NetworkSave save={save} nodeName={nodeName} viewerAccount={viewerAccount} /> : null}
          {part.source && typeof part.source === "object" ? <SourceLine source={part.source} /> : null}
          {lines.map((line, i) => (
            <div key={`line-${i}`} className={styles.meta}>
              {line}
            </div>
          ))}
          {part.validation ? <ValidationBlock validation={part.validation} /> : null}
          {(part.kind === "content" || part.kind === "node") && part.preview ? <CodePreview text={part.preview} /> : null}
          {runDetails && part.kind === "node"
            ? (part.lines ?? []).filter((line) => line !== part.connectedTo).map((line, i) => (
                <div key={`detail-${i}`} className={styles.meta} data-curio-run-details="">
                  {line}
                </div>
              ))
            : null}
          {undoControl ? <div className={styles.changeFoot}>{undoControl}</div> : null}
          {question}
          {keptLine}
        </>
      )}
      {said ? (
        <div className={styles.error} role="alert">
          {said}
        </div>
      ) : null}
    </div>
  );
};
