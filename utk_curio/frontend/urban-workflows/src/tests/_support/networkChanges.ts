/**
 * The cards of `network.fix` and the answers to their Undos, as the server
 * writes them: `networkChanges.cases.json`, which the server's tests hold its
 * half to. The card of seven fixes, numbered 1, 2, 4, 5, 6, 7 and 8, the cards
 * of a save, and each Undo the file names, with the card it leaves and what
 * the server answers.
 */
import cases from "../../components/agents/content/networkChanges.cases.json";
import type { AgentChangePart, AgentNetworkFixes, AgentUndoResult } from "../../services/agents";

export type FixesCard = AgentChangePart & { network: AgentNetworkFixes };

/** One Undo of the seven fixes: what it asks for, and what it leaves, or why
 * the server refuses it. */
export interface NetworkUndo {
  about: string;
  asks: { fix?: number };
  status?: string;
  edits?: number;
  undone?: number[];
  kept?: Array<{ n: number; message: string }>;
  refused?: { status: number; message: string };
}

/** The Map Editor the cards are of, by the name its header shows. */
export const NODE = cases.node;
export const SEVEN_FIXES = cases.fixed as unknown as FixesCard;
/** The card of a save the dataflow's owner, Ana, asked for, whose node feeds
 * one Data Export, and of one an editor asked for, whose node feeds none. */
export const SAVED = cases.saved.owner as unknown as AgentChangePart;
export const SAVED_BY_AN_EDITOR = cases.saved.editor as unknown as AgentChangePart;
/** Ana's account, by which the page knows that she reads the card. */
export const OWNER = cases.saved.owner.network.save.owner.account;
/** The canvas change of a save, and the answer to its Undo. */
export const SAVE_ON = cases.saved.canvas as { kind: "node-save-output-applied"; nodeId: string; saveOutputDataset: boolean };
export const SAVE_UNDONE = cases.saved.undoAnswer as unknown as AgentUndoResult;

/** The Undo the file says *about* of. */
export function undoOf(about: string): NetworkUndo {
  const found = (cases.undos.cases as NetworkUndo[]).find((undo) => undo.about === about);
  if (!found) throw new Error(`networkChanges.cases.json has no Undo said to be: ${about}`);
  return found;
}

/** Fix 5 alone. */
export const UNDO_ONE = undoOf("One fix");
/** Fix 2 alone, refused while fix 5 builds on it. */
export const UNDO_REFUSED = undoOf("A fix that made the line a later one ends on");
/** All seven, of which fix 2 stays. */
export const UNDO_ALL_BUT_ONE = undoOf("All of them, after that same edit. The split stays, and the rest go");
/** All seven. */
export const UNDO_ALL = undoOf("All of them");

/** *card* once the fixes *undone* are taken out, *edits* being left. */
export function cardWithout(card: FixesCard, undone: number[], edits: number): FixesCard {
  const fixes = card.network.fixes.map((fix) => (undone.includes(fix.n) ? { ...fix, status: "undone" } : fix));
  const status = fixes.every((fix) => fix.status === "undone") ? "undone" : "applied";
  return { ...card, status, network: { ...card.network, edits, fixes } };
}

/** The card of seven fixes as *undo* leaves it. */
export function cardAfter(undo: NetworkUndo): FixesCard {
  return cardWithout(SEVEN_FIXES, undo.undone ?? [], undo.edits ?? SEVEN_FIXES.network.edits);
}

/** What the server answers *undo* with. */
export function answerTo(undo: NetworkUndo): AgentUndoResult {
  const { status, network } = cardAfter(undo);
  return { ...cases.undoAnswer.answer, status, network, kept: undo.kept ?? [] } as unknown as AgentUndoResult;
}

/** The one answer the file holds whole, that of the Undo that kept a fix. */
export const WHOLE_ANSWER = cases.undoAnswer.answer as unknown as AgentUndoResult;
