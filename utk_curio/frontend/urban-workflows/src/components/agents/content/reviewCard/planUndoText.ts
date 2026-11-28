/**
 * What a plan's card says when people typed into the plan's nodes after it
 * landed (`plans._undo_plan`'s `typed`): the question its Undo asks first,
 * and the line its card keeps once undone anyway.
 *
 * The viewer is "you", first; everyone else is named as the history names
 * them, each once. A node is named as its header shows it, whole, and names
 * are joined as "A and B", "A, B and C" (5.1's labels rule: no name is cut).
 */
import type { AgentPlanTypedNode } from "../../../../services/agents";

/** What the question's button that goes ahead says on hover. */
export const UNDO_ANYWAY_HINT = "Removes the plan's nodes, with what was typed into them";
/** What the question's default button says on hover. */
export const KEEP_HINT = "Leaves the plan and its nodes as they are";
/** A person the history names by no name. */
const SOMEONE = "Someone";

/** One piece of a sentence: a node's name, which the question sets in bold, or words. */
export interface SentencePart {
  text: string;
  node?: boolean;
}

/** *items* joined as a sentence lists them: "A", "A and B", "A, B and C". */
function joined<T>(items: readonly T[], separator: (last: boolean) => T): T[] {
  return items.flatMap((item, i) =>
    i === 0 ? [item] : [separator(i === items.length - 1), item],
  );
}

/** Who typed, each once: the viewer first, as "you", then the others in the
 * order they first typed, by their names. */
function typists(typed: readonly AgentPlanTypedNode[], viewerAccount: string | null): string[] {
  const accounts: string[] = [];
  const names = new Map<string, string>();
  for (const node of typed) {
    for (const person of node.by) {
      if (accounts.includes(person.account)) continue;
      accounts.push(person.account);
      names.set(person.account, person.name?.trim() || SOMEONE);
    }
  }
  const viewer = viewerAccount !== null && accounts.includes(viewerAccount);
  const others = accounts.filter((account) => account !== viewerAccount).map((account) => names.get(account)!);
  return viewer ? ["you", ...others] : others;
}

/** Who typed, as a sentence names them: "you and Ana", "Ana, Ben and Cleo". */
function who(typed: readonly AgentPlanTypedNode[], viewerAccount: string | null): string {
  const names = typists(typed, viewerAccount);
  return joined(names, (last) => (last ? " and " : ", ")).join("") || SOMEONE;
}

/** The sentence's first word with a capital. */
function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The nodes' names, each a part of its own, joined. */
function nodes(typed: readonly AgentPlanTypedNode[]): SentencePart[] {
  return joined<SentencePart>(
    typed.map((node) => ({ text: node.name, node: true })),
    (last) => ({ text: last ? " and " : ", " }),
  );
}

/** The question a plan's Undo asks first: "You typed into **Branch points**
 * and **Library branch map** after this plan landed. Undo removes them with
 * what you typed." */
export function planUndoQuestion(
  typed: readonly AgentPlanTypedNode[],
  viewerAccount: string | null,
): SentencePart[] {
  const people = who(typed, viewerAccount);
  return [
    { text: `${capital(people)} typed into ` },
    ...nodes(typed),
    { text: ` after this plan landed. Undo removes ${typed.length === 1 ? "it" : "them"} with what ${people} typed.` },
  ];
}

/** The line a plan's card keeps once undone anyway: "What you typed into
 * Branch points and Library branch map is kept in Provenance, in the version
 * before this Undo." */
export function planUndoKeptLine(typed: readonly AgentPlanTypedNode[], viewerAccount: string | null): string {
  const names = nodes(typed).map((part) => part.text).join("");
  return `What ${who(typed, viewerAccount)} typed into ${names} is kept in Provenance, in the version before this Undo.`;
}

/** The text of a sentence's parts. */
export function sentenceText(parts: readonly SentencePart[]): string {
  return parts.map((part) => part.text).join("");
}
