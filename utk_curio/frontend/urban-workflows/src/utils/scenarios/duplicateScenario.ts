/**
 * Duplicate scenario (#662): where a copy of a scenario's nodes goes, and the
 * scenario the copy makes. The In project card's Duplicate scenario runs it
 * (`useScenarioActions`), and the Dataflow Builder's `scenario.duplicate` runs
 * its twin, `utk_curio/backend/app/scenario_catalog/domain/duplicate_scenario.py`.
 * Both read one table of cases, `duplicateScenario.cases.json` beside this
 * module.
 *
 * - The copy goes straight down, below the nodes it copies, with a gap
 *   (Duplicate selection's rule too).
 * - The scenario is named "Scenario N" unless a name is given, wears the next
 *   color, and is in the same set with the same shared context. It has no
 *   outcomes: the copy feeds nothing until it is connected, and the next save
 *   then fills them with what it feeds.
 * - A collapsed scenario's copy is collapsed too, its box just below the
 *   original's.
 */
import type { Scenario } from "./scenarioModel";
import { nextScenarioColor, nextScenarioName } from "./scenarioEdits";

/** Room left between a selection and its duplicate, below it. */
export const DUPLICATE_GAP = 80;
/** A scenario box's header: the scenario's name, and how to open it. */
export const SCENARIO_BOX_HEADER = 58;
/** A collapsed box's card, one per node. */
export const CARD_HEIGHT = 58;
export const CARD_GAP = 8;
export const BOX_PAD = 10;

/** How tall a collapsed box of *count* cards under a header *header* tall is. */
export function cardsHeight(count: number, header: number): number {
  return header + count * (CARD_HEIGHT + CARD_GAP) - (count ? CARD_GAP : 0) + BOX_PAD;
}

/** How tall a collapsed scenario's box of *nodeIds* is. */
export function scenarioBoxHeight(nodeIds: readonly string[]): number {
  return cardsHeight(nodeIds.length, SCENARIO_BOX_HEADER);
}

/** A node where the canvas draws it: its top left corner and its height. */
export interface PlacedNode {
  id: string;
  x: number;
  y: number;
  height: number;
}

/** How far a copy of the nodes *placed* moves: straight down, to below them. */
export function duplicateOffset(placed: readonly Pick<PlacedNode, "y" | "height">[]): { x: number; y: number } {
  const top = Math.min(...placed.map((n) => n.y));
  const bottom = Math.max(...placed.map((n) => n.y + n.height));
  return { x: 0, y: bottom - top + DUPLICATE_GAP };
}

/**
 * The scenario a copy of *scenario*'s nodes makes, among *scenarios*. *ids* is
 * each original node's copy, *placed* where the dataflow's nodes are, which
 * puts a collapsed scenario's box when it has none of its own.
 */
export function scenarioCopy(
  scenarios: readonly Scenario[],
  scenario: Scenario,
  copy: {
    id: string;
    ids: ReadonlyMap<string, string>;
    placed: readonly Pick<PlacedNode, "id" | "x" | "y">[];
    name?: string;
  },
): Scenario {
  let box: { x: number; y: number } | undefined;
  if (scenario.collapsed) {
    const members = copy.placed.filter((n) => scenario.nodes.includes(n.id));
    const at = scenario.box ?? {
      x: Math.min(...members.map((n) => n.x)),
      y: Math.min(...members.map((n) => n.y)),
    };
    box = { x: at.x, y: at.y + scenarioBoxHeight(scenario.nodes) + DUPLICATE_GAP };
  }
  return {
    id: copy.id,
    name: copy.name ?? nextScenarioName(scenarios),
    color: nextScenarioColor(scenarios),
    nodes: scenario.nodes.map((n) => copy.ids.get(n)).filter((n): n is string => Boolean(n)),
    ...(scenario.set ? { set: scenario.set } : {}),
    ...(scenario.context ? { context: [...scenario.context] } : {}),
    outcomes: [],
    ...(box ? { collapsed: true, box } : {}),
  };
}
