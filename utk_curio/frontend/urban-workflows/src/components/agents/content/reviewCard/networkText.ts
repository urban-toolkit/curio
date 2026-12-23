/**
 * What the cards of `network.fix` say: the fixes of a network of lines, and
 * the Save output of the Map Editor that holds them, turned on. The titles of
 * the fixes are the server's words, and why a line was left is the agent's:
 * both are shown as they are, never read as markup.
 */
import type { AgentNetworkFixes, AgentNetworkSave } from "../../../../services/agents";

type Save = AgentNetworkSave["save"];

/** "1 fix", "7 fixes". */
function counted(count: number, one: string, several: string): string {
  return `${count} ${count === 1 ? one : several}`;
}

/** "a1", "a1 and b1", "a1, b1 and c1". */
function listed(names: string[]): string {
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** The card's title, naming the node as its header does now: "7 fixes in
 * Sidewalk network, fixed", the fixes the call made, those undone since among
 * them, or "Turned on Save output of Sidewalk network, fixed". */
export function networkTitle(network: AgentNetworkFixes | AgentNetworkSave, nodeName: string): string {
  if ("save" in network) return `Turned on Save output of ${nodeName}`;
  return `${counted(network.fixes.length, "fix", "fixes")} in ${nodeName}`;
}

/** Where the fixes are in the node: "11 edits in its list, each labelled
 * Network Fixer." */
export function editsLine({ by, edits }: AgentNetworkFixes): string {
  return `${counted(edits, "edit", "edits")} in its list, ${edits === 1 ? "" : "each "}labelled ${by}.`;
}

/** The lines the agent left, with why: "Left as they are: d1 ends at a wall,
 * and b1 and c1 cross on a bridge."; null when it left none. */
export function leftLine(left: AgentNetworkFixes["left"]): string | null {
  if (left.length === 0) return null;
  const places = left.map(({ lines, why }) => `${listed(lines)} ${why}`);
  const last = places.length - 1;
  return `Left as they are: ${places.map((place, i) => (i > 0 && i === last ? `and ${place}` : place)).join(", ")}.`;
}

/** Whose Data Catalog keeps the node's output, by what name, and when. An
 * editor's own runs save nothing: the copy is the owner's, from the owner's
 * runs. */
export function saveRows({ name, owner }: Save, nodeName: string | null): Array<{ name: string; text: string }> {
  return [
    { name: "Kept in", text: `${owner === null ? "the" : `${owner}'s`} Data Catalog, under Saved outputs` },
    { name: "As", text: `${nodeName ?? name}: the node's name, so a new name on the node names the next one` },
    {
      name: "When",
      text: owner === null ? "at each run of the node, from its next one" : `at each run of the node by ${owner}, from the next one`,
    },
  ];
}

/** How a person gets the node's output as a file. */
function fileWords(exports: string[]): string {
  if (exports.length === 0) {
    return "Connect a Data Export node below the node: it writes one at each run, and its Download saves it.";
  }
  if (exports.length === 1) {
    return `${exports[0]}, the Data Export node below, writes one at each run; its Download saves it.`;
  }
  return `${listed(exports)}, the Data Export nodes below, each write one at each run; their Download saves it.`;
}

/** What to do with a saved network, each a bold lead and how. When an editor
 * asked, the copy is in the owner's Data Catalog, where only the owner finds
 * it, so the words name the owner for whoever reads the chat. */
export function saveNext({ owner, exports }: Save): Array<{ lead: string; text: string }> {
  const file = fileWords(exports);
  if (owner === null) {
    return [
      {
        lead: "Use it in another dataflow.",
        text: "There, Browse Data Catalog + in the Datasets palette finds it by its name; add it, then drag it onto the canvas.",
      },
      { lead: "Get a GeoJSON file.", text: `${file} The Data Catalog's Export gives one too.` },
    ];
  }
  return [
    {
      lead: `Use it in another dataflow of ${owner}'s.`,
      text: `There, ${owner} finds it by its name with Browse Data Catalog + in the Datasets palette, adds it, then drags it onto the canvas.`,
    },
    { lead: "Get a GeoJSON file.", text: file },
  ];
}
