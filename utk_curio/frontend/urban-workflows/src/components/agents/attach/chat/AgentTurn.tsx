import React from "react";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { faRobot } from "@fortawesome/free-solid-svg-icons";

import {
  DATASET_SELECT_CAPABILITY,
  declaresCapability,
  doneRunWords,
  fixCardId,
  installsIntoAccount,
  NODE_BUILD_CAPABILITY,
  SKILL_USE_WORDS,
  skillsUsedBy,
  type AgentAttachment,
  type AgentCardPart,
  type AgentChangePart,
  type AgentDatasetCandidatesPart,
  type AgentDatasetPick,
  type AgentDatasetSelection,
  type AgentDelegationPart,
  type AgentNetworkCheckPart,
  type AgentPicturePart,
  type AgentProposalPart,
  type AgentReportPart,
  type AgentSessionTurn,
  type AgentSolveAttemptsPart,
  type AgentSourcePickPart,
  type RunStatusDisplay,
} from "../../../../services/agents";
import { AgentChangeCard } from "../../content/AgentChangeCard";
import { AgentChatCard } from "../../content/AgentChatCard";
import { AgentDatasetCandidatesCard } from "../../content/AgentDatasetCandidatesCard";
import { AgentSolveAttemptsCard } from "../../content/AgentSolveAttemptsCard";
import { AgentDelegationEntry } from "../../content/AgentDelegationEntry";
import { AgentNetworkCheckCard } from "../../content/AgentNetworkCheckCard";
import { AgentPackageToolCard } from "../../content/AgentPackageToolCard";
import { AgentPictureCard } from "../../content/AgentPictureCard";
import { AgentReportCard, picturesQuoted, RunTheChecksAgain } from "../../content/AgentReportCard";
import { AgentReviewCard } from "../../content/AgentReviewCard";
import { SafeAgentContent } from "../../content/SafeAgentContent";
import { AgentRunStatusLine } from "../AgentRunStatusLine";
import { LlmConfigAction } from "../../../llmConfigs/LlmConfigAction";
import styles from "../AgentChatPanel.module.css";
import type { NodeChat } from "../../content/reviewCard/PlanNodesList";
import type { RowSources } from "../../content/reviewCard/PlanNodeRow";
import {
  callsHeldWords,
  callsNotRunIn,
  callsOnlyWords,
  drawsNothing,
  failedCallWords,
  isPackageToolCard,
  lastingToolFailures,
  planNodeStateFor,
  saysOfACardGone,
  shownReplyText,
  toolsCalledBy,
  type PlanLive,
} from "./chatPanelDerived";

/** The callbacks a turn's cards may need: an install's review, a change's
 * Undo, a landed plan's rows. */
export interface AgentTurnActions {
  onComposePrompt: (prompt: string) => void;
  /** A link the agent wrote to another Curio page: the owner decides whether leaving the dataflow needs a confirmation first. */
  onInternalLink?: (to: string) => void;
  onOpenAgentChat?: (attachmentId: string) => void;
  delegateExists?: (attachmentId: string) => boolean;
  /** The name of the agent another attachment binds, from the live list. */
  agentNameOf?: (attachmentId: string) => string | null;
  /** Record a pick on a card in this node Finder's chat, naming the card it
   * was made on (*discoveryId*) when the card has an id. */
  onRecordDatasetSelection?: (picks: AgentDatasetPick[], discoveryId?: string) => Promise<AgentDatasetSelection>;
  /** Record a pick on a node's candidates card in the chat that asked for
   * them: on the route of the node's Dataset Finder, *finderAttachmentId*,
   * naming the card. */
  onRecordSourcePick?: (
    finderAttachmentId: string,
    picks: AgentDatasetPick[],
    discoveryId?: string,
  ) => Promise<AgentDatasetSelection>;
  /** Another attachment of the dataflow, from the live list: a candidates
   * card in the chat that asked reads its node's Finder's record from it.
   * Null once the list no longer holds it; undefined with no list to read. */
  attachmentOf?: (attachmentId: string) => AgentAttachment | null | undefined;
  /** Whether a node is on the canvas; omitted, every node is taken as there. */
  nodeOnCanvas?: (nodeId: string) => boolean;
  /** Brings the card *discoveryId* into view when this chat holds it, else
   * opens the chat of its node's Finder (*finderAttachmentId*). */
  showCardOf?: (discoveryId: string | null, finderAttachmentId: string | null) => void;
  /** What this chat's agent is attached to, by the name its header shows: a
   * node's Dataset Finder names its card for its node. */
  targetName?: string | null;
  /** A build runs on this agent's plan: no plan row's Solve starts. */
  buildRunning?: boolean;
  /** What runs on this agent's plan now: each row of its card says its node's. */
  planLive?: PlanLive;
  /** A plan node's own agent, whose chat its row's name opens. */
  nodeChatOf?: (nodeId: string) => NodeChat | null;
  /** Where a plan node that waits for the person's pick finds its sources:
   * this chat or its Dataset Finder's, which its row goes to. */
  sourcesOf?: (nodeId: string, wait?: "pick" | "search") => RowSources | null;
  /** The name a node's header shows, null when the node is not on the
   * canvas: a change card's title names its node by it. */
  nodeNameOf?: (nodeId: string) => string | null;
  onImportDataset?: (
    file: File,
    discoverySource?: import("../../../../services/datasetCatalog/datasetCatalogTypes").DatasetDiscoverySourceInput,
  ) => Promise<string | null>;
  onApplyProposal?: (proposalId: string) => Promise<unknown>;
  /** dev/84: a package.install proposal applies THROUGH the install review dialog. */
  beginPackageReview: (proposalId: string, dirName: string) => Promise<unknown>;
  onDismissProposal?: (proposalId: string) => Promise<void>;
  /** Undo a change this attachment's agent made; with *anyway*, a plan
   * people typed into is undone all the same; with *fix*, one fix of a
   * network of lines goes, by its number. */
  onUndoChange?: (changeId: string, anyway?: boolean, fix?: number) => Promise<unknown>;
  /** The viewer's account: a plan's card names the viewer "you" among who
   * typed into its nodes. */
  viewerAccount?: string | null;
  /** Why the server refused the last Undo, Apply or Dismiss of the card of
   * a change or a proposal, by its id, or that of one fix of a change
   * (`fixCardId`), as the chat keeps it. */
  refusalOf?: (cardId: string) => string | null;
  onSolvePlanNode?: (ref: string, onLine?: (line: string) => void) => Promise<void>;
  onRunPlanNode?: (ref: string, onLine?: (line: string) => void) => Promise<void>;
  /** An invited editor's chat: an install waits for the owner's review. */
  installsWaitForOwner?: boolean;
  /** Reads a picture the chat's turns saw (view.picture), for whoever asked
   * for it alone; omitted, the asker's card shows no picture. */
  readPicture?: (pictureId: string) => Promise<Blob>;
  /** Sends a message in this chat, as its Send does: a report's "Run the
   * checks again". Omitted, no card sends one. */
  onSendMessage?: (message: string) => void;
}

/**
 * One agent turn (split out of `AgentChatPanel.tsx` by memo dev/142, F4):
 * the avatar, the message, every typed content part it carries, the lines
 * that stay under it, and its meta line. Agent rich content renders ONLY
 * through the safe renderer (REQ-SEC-002); error markers and the lines under
 * the reply are plain text.
 *
 * Under the reply stays what a person acts on: a failed call's reason, that
 * a canvas agent changed nothing, a reply still running, stopped or failed.
 * What the run used (its skills, its time and tokens, the tools it called,
 * the cards of its trace, what ran a task it handed on) shows only with the
 * viewer's Show run details (*runDetails*).
 */
export const AgentTurn: React.FC<{
  turn: AgentSessionTurn;
  attachment: AgentAttachment;
  tint: string;
  meta: RunStatusDisplay | null;
  actions: AgentTurnActions;
  /** A canvas agent's reply that changed nothing on the canvas (#243). */
  canvasUnchanged?: boolean;
  /** The viewer shows run details. */
  runDetails?: boolean;
  /** A card in the chat shows the candidates the reply printed
   * (`candidatesShownFor`), which its words then leave out. */
  candidatesShown?: boolean;
  /** The chat's newest turn: a report's "Run the checks again" shows under it alone. */
  newest?: boolean;
}> = ({
  turn: t,
  attachment,
  tint,
  meta,
  actions,
  canvasUnchanged = false,
  runDetails = false,
  candidatesShown = false,
  newest = false,
}) => {
  // An agent on a node that records the dataset the node loads.
  const isFinderOnNode =
    declaresCapability(attachment, DATASET_SELECT_CAPABILITY) && attachment.target.kind === "node";
  // #447: the failed tool calls that keep their reason under the reply.
  const failedCalls = lastingToolFailures(t);
  const usedSkills = t.error || !runDetails ? [] : skillsUsedBy(t.execution);
  const toolsCalled = runDetails && !t.error ? toolsCalledBy(t) : [];
  // How the reply ended: running, stopped and failed are always said; a reply
  // that finished says its time and tokens with Show run details, on the one
  // line of its run's details (board S02-details).
  const shownMeta = meta && (meta.kind !== "done" || runDetails) ? meta : null;
  const runWords = shownMeta?.kind === "done" ? doneRunWords(shownMeta) : null;
  const detailsLine = runDetails && !t.error && (usedSkills.length > 0 || runWords !== null || toolsCalled.length > 0);
  // An install on an invited editor's chat is the owner's to review.
  const waitsForOwner = (part: AgentProposalPart) =>
    Boolean(actions.installsWaitForOwner) && installsIntoAccount(part.tool);
  // A node's own Dataset Finder: the chats that asked for its candidates hold
  // the same card, the one its record offers now, while their agents are on
  // the dataflow.
  const ownNode = attachment.target.targetId ?? null;
  const ownRecord = isFinderOnNode ? attachment.sourceRecord ?? null : null;
  // The reply's words, but for the candidates it printed where a card shows
  // them and the calls it wrote as text that the server marked as not run
  // (board F4).
  const notRun = t.error ? 0 : callsNotRunIn(t);
  const callsNotRun = notRun > 0;
  const shownText = t.error ? t.text : shownReplyText(t.text, { candidatesShown, callsNotRun });
  // A reply that was only such calls says so in place of its words; one
  // that held one beside its own words says so under them.
  const callsOnly = callsNotRun && t.text.trim() !== "" && !shownText;
  // The report an agent that checks ends with: a picture one of its findings
  // shows takes no card of its own, and the newest reply's report offers to
  // run its checks again.
  const turnReports = t.error ? [] : (t.content ?? []).filter((p): p is AgentReportPart => p.type === "report");
  const quoted = new Set(turnReports.flatMap((part) => [...picturesQuoted(part)]));
  const runsAgain =
    newest &&
    Boolean(actions.onSendMessage) &&
    turnReports.some((part) => (part.checks ?? []).length > 0 || (part.tries ?? []).length > 0);
  // A reply that was only candidates its card shows, with nothing else to
  // draw, takes no place in the chat (board S08); nor does a Finder's line
  // about a card its chat no longer holds, whose reply is drawn whole.
  if (
    saysOfACardGone(t, (id) => actions.delegateExists?.(id) ?? true) ||
    (!callsOnly &&
      drawsNothing(t, shownText, runDetails, { failedCalls: failedCalls.length, meta: Boolean(shownMeta), canvasUnchanged }))
  ) {
    return null;
  }
  return (
    <div className={styles.agentRow}>
      <span className={`${styles.agentRowAvatar} ${tint}`} aria-hidden="true">
        <FontAwesomeIcon icon={faRobot} />
      </span>
      <div className={styles.agentCol}>
        <div className={`${styles.msgAgent} ${t.error ? styles.msgError : ""}`}>
          {t.error ? (
            t.text
          ) : shownText ? (
            <SafeAgentContent text={shownText} onInternalLink={actions.onInternalLink} />
          ) : callsOnly ? (
            <span className={styles.turnCallsOnly}>{callsOnlyWords(notRun)}</span>
          ) : null}
          {t.error ? <LlmConfigAction remedy={t.remedy} /> : null}
          {turnReports.map((part, j) => (
            <AgentReportCard
              key={`report-${j}`}
              part={part}
              viewerAccount={actions.viewerAccount ?? null}
              nodeNameOf={actions.nodeNameOf}
              readPicture={actions.readPicture}
            />
          ))}
          {(t.content ?? [])
            .filter((p): p is AgentNetworkCheckPart => p.type === "networkCheck")
            .map((part, j) => (
              <AgentNetworkCheckCard key={`network-${j}`} part={part} />
            ))}
          {(t.content ?? []).filter(isPackageToolCard).map((part, j) => (
            <AgentPackageToolCard key={`package-tool-${j}`} part={part} category={attachment.category} tintClassName={tint} />
          ))}
          {(t.content ?? [])
            .filter((p): p is AgentPicturePart => p.type === "picture" && !quoted.has((p as AgentPicturePart).pictureId))
            .map((part, j) => (
              // A chart or a map the turn looked at: the picture in the
              // asker's chat, and what it showed in everyone else's.
              <AgentPictureCard
                key={part.pictureId ?? `picture-${j}`}
                part={part}
                viewerAccount={actions.viewerAccount ?? null}
                nodeName={actions.nodeNameOf?.(part.nodeId) ?? null}
                readPicture={actions.readPicture}
              />
            ))}
          {(t.content ?? [])
            .filter((p): p is AgentCardPart => p.type === "card" && (runDetails || (p as AgentCardPart).runDetails !== true))
            .map((card, j) => (
              <AgentChatCard key={j} card={card} tintClassName={tint} />
            ))}
          {(t.content ?? [])
            .filter((p): p is AgentDatasetCandidatesPart => p.type === "datasetCandidates")
            .map((part, j) => (
              <AgentDatasetCandidatesCard
                key={`cand-${j}`}
                part={part}
                tintClassName={tint}
                // A card that records its own pick (Use this source) leaves
                // the message box alone; one with no pick of its own composes
                // the message that confirms its selection.
                onComposePrompt={
                  actions.onRecordDatasetSelection && isFinderOnNode ? undefined : actions.onComposePrompt
                }
                // dev/114: in the chat of an agent that builds nodes, the
                // runtime minted these from a dataset.discover delegation, so
                // the confirmation asks it to build.
                variant={declaresCapability(attachment, NODE_BUILD_CAPABILITY) ? "builder" : "finder"}
                // Any other agent hands a source to the agent it hands nodes
                // to build to, named as that agent's manifest names it.
                handoffName={attachment.nodeBuildDelegate}
                // dev/126: an agent that records selections, attached to a
                // NODE, records the confirmed source for it, which the node's
                // next Solve reads, naming the card it was made on.
                onRecordSelection={
                  actions.onRecordDatasetSelection && isFinderOnNode
                    ? (picks) =>
                        part.discoveryId
                          ? actions.onRecordDatasetSelection!(picks, part.discoveryId)
                          : actions.onRecordDatasetSelection!(picks)
                    : undefined
                }
                // dev/132: and the Import button under a portal row's download
                // steps: the same catalog import as the drawer footer.
                onImportDataset={actions.onImportDataset && isFinderOnNode ? actions.onImportDataset : undefined}
                // The Finder's card is named for its node and follows its
                // record: Recorded where the pick was made, and closed once
                // newer candidates replaced it.
                {...(isFinderOnNode
                  ? {
                      nodeLabel: actions.targetName ?? null,
                      nodeId: ownNode,
                      record: ownRecord,
                      waitsForPick: Boolean(ownNode && (attachment.waitsForYou ?? []).includes(ownNode)),
                      discoveryId: part.discoveryId ?? null,
                      onShowNewest: actions.showCardOf
                        ? () => actions.showCardOf!(ownRecord?.discoveryId ?? null, null)
                        : null,
                    }
                  : {})}
              />
            ))}
          {(t.content ?? [])
            .filter((p): p is AgentSourcePickPart => p.type === "sourcePick")
            .map((part, j) => {
              // A node's candidates in the chat that asked for them: the pick
              // records on the node's Dataset Finder, naming this card, and
              // the card follows that Finder's record, from the live list, as
              // its own card does. A Finder the list no longer holds closes
              // it (null); with no list to read (undefined) it stays open.
              const finder = actions.attachmentOf?.(part.finderAttachmentId);
              const finderName = finder ? actions.agentNameOf?.(part.finderAttachmentId) ?? finder.name : null;
              return (
                <AgentDatasetCandidatesCard
                  key={`pick-${part.nodeId}-${j}`}
                  part={{ type: "datasetCandidates", lanes: part.lanes, laneOrder: part.laneOrder, rowOrder: part.rowOrder }}
                  tintClassName={tint}
                  nodeLabel={part.nodeLabel}
                  nodeId={part.nodeId}
                  onRecordSelection={
                    actions.onRecordSourcePick
                      ? (picks) =>
                          part.discoveryId
                            ? actions.onRecordSourcePick!(part.finderAttachmentId, picks, part.discoveryId)
                            : actions.onRecordSourcePick!(part.finderAttachmentId, picks)
                      : undefined
                  }
                  onImportDataset={actions.onRecordSourcePick ? actions.onImportDataset : undefined}
                  record={finder?.sourceRecord ?? null}
                  waitsForPick={finder ? (finder.waitsForYou ?? []).includes(part.nodeId) : true}
                  discoveryId={part.discoveryId ?? null}
                  finderPresent={finder !== null}
                  nodePresent={actions.nodeOnCanvas ? actions.nodeOnCanvas(part.nodeId) : true}
                  onShowNewest={
                    actions.showCardOf
                      ? () => actions.showCardOf!(finder?.sourceRecord?.discoveryId ?? null, part.finderAttachmentId)
                      : null
                  }
                  finderChat={
                    finder && finderName && actions.onOpenAgentChat
                      ? { name: finderName, onOpen: () => actions.onOpenAgentChat!(part.finderAttachmentId) }
                      : null
                  }
                />
              );
            })}
          {(t.content ?? [])
            .filter((p): p is AgentSolveAttemptsPart => p.type === "solveAttempts")
            .map((part, j) => (
              // dev/127: every attempt to fix this node, with the code it ran.
              <AgentSolveAttemptsCard
                key={`attempts-${part.nodeId}-${j}`}
                part={part}
                tintClassName={tint}
                onOpenChat={actions.onOpenAgentChat}
                agentName={part.attachmentId ? actions.agentNameOf?.(part.attachmentId) ?? null : null}
              />
            ))}
          {(t.content ?? [])
            .filter((p): p is AgentDelegationPart => p.type === "delegation")
            .map((part, j) => (
              <AgentDelegationEntry
                key={`dlg-${j}`}
                part={part}
                onOpenChat={actions.onOpenAgentChat}
                delegateExists={actions.delegateExists}
                runDetails={runDetails}
              />
            ))}
          {(t.content ?? [])
            .filter((p): p is AgentChangePart => p.type === "change")
            .map((part, j) => (
              <AgentChangeCard
                key={part.changeId ?? j}
                part={part}
                tintClassName={tint}
                onUndo={actions.onUndoChange}
                viewerAccount={actions.viewerAccount ?? null}
                refusal={actions.refusalOf?.(part.changeId) ?? null}
                refusalOfFix={(n) => actions.refusalOf?.(fixCardId(part.changeId, n)) ?? null}
                planNodeState={planNodeStateFor(attachment, part, Boolean(actions.buildRunning), actions.planLive)}
                onSolvePlanNode={actions.onSolvePlanNode}
                onRunPlanNode={actions.onRunPlanNode}
                onOpenAgentChat={actions.onOpenAgentChat}
                delegateExists={actions.delegateExists}
                agentNameOf={actions.agentNameOf}
                nodeChatOf={actions.nodeChatOf}
                sourcesOf={actions.sourcesOf}
                nodeName={part.nodeId ? actions.nodeNameOf?.(part.nodeId) ?? null : null}
                runDetails={runDetails}
              />
            ))}
          {(t.content ?? [])
            .filter((p): p is AgentProposalPart => p.type === "proposal")
            .map((part, j) => (
              <AgentReviewCard
                key={part.proposalId ?? j}
                part={part}
                tintClassName={tint}
                waitsForOwner={waitsForOwner(part)}
                onApply={
                  waitsForOwner(part)
                    ? undefined
                    : part.tool === "package.install" && actions.onApplyProposal
                      ? (proposalId) => actions.beginPackageReview(proposalId, part.pins?.dirName ?? "")
                      : actions.onApplyProposal
                }
                onDismiss={waitsForOwner(part) ? undefined : actions.onDismissProposal}
                refusal={actions.refusalOf?.(part.proposalId) ?? null}
              />
            ))}
        </div>
        {runsAgain ? <RunTheChecksAgain onSend={actions.onSendMessage!} /> : null}
        {/* Why a call failed: what it did in plain words, and its tool's id
            with Show run details. */}
        {failedCalls.map((call, j) => (
          <div key={`call-${j}`} className={styles.turnNote}>
            {runDetails ? `${call.tool} · ${call.reason}` : failedCallWords(call)}
          </div>
        ))}
        {canvasUnchanged ? <div className={styles.turnNote}>No changes were made to the canvas</div> : null}
        {callsNotRun && shownText ? <div className={styles.turnNote}>{callsHeldWords(notRun)}</div> : null}
        {/* Per-reply execution status (dev/80 amendment): running while THIS
            reply streams, stopped or failed; a reply that finished says its
            time and tokens on its run's line below. */}
        {shownMeta && runWords === null ? (
          <div className={styles.turnMeta}>
            <AgentRunStatusLine display={shownMeta} tintClassName={tint} />
          </div>
        ) : null}
        {/* A turn stopped while its builders' check ran a node: nothing the
            run made is kept, and the node's code stays as written. */}
        {t.execution?.stoppedNote ? <div className={styles.turnNote}>{t.execution.stoppedNote}</div> : null}
        {/* With Show run details, what the reply's run used, on one line
            (board S02-details): the skills it held or loaded, each saying on
            hover how the run came to hold it; its time and tokens; and the
            tools it called. */}
        {detailsLine ? (
          <div className={`${styles.turnNote} ${styles.turnSkills}`} data-curio-run-details="true">
            {[
              usedSkills.length > 0 ? (
                <span data-curio-reply-skills="true">
                  skills{" "}
                  {usedSkills.map((skill, j) => (
                    <React.Fragment key={skill.name}>
                      {j > 0 ? ", " : null}
                      <span data-tooltip={SKILL_USE_WORDS[skill.use]}>
                        {skill.name}
                      </span>
                    </React.Fragment>
                  ))}
                </span>
              ) : null,
              runWords ? (
                <span data-tooltip={shownMeta?.kind === "done" && shownMeta.answeredBy ? `answered by ${shownMeta.answeredBy}` : undefined}>
                  {runWords}
                </span>
              ) : null,
              toolsCalled.length > 0 ? (
                <span data-curio-reply-tools="true">
                  tools{" "}
                  {toolsCalled.map((tool, j) => (
                    <React.Fragment key={tool}>
                      {j > 0 ? ", " : null}
                      <span className={styles.turnTool} data-curio-code="true">{tool}</span>
                    </React.Fragment>
                  ))}
                </span>
              ) : null,
            ]
              .filter((part) => part !== null)
              .map((part, j) => (
                <React.Fragment key={j}>
                  {j > 0 ? " · " : null}
                  {part}
                </React.Fragment>
              ))}
          </div>
        ) : null}
      </div>
    </div>
  );
};
