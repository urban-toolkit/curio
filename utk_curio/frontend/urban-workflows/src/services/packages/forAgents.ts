/**
 * What a package gives Curio's agents: the tools it defines and the skills it
 * ships, as its details and the review before it is added list them, and who
 * holds them, in words.
 */
import type { PackagePayload } from "./types";

/** What a row is: a tool that reads, a tool that changes, or a skill. */
export type ForAgentsChip = "Reads" | "Changes" | "Skill";

/** One tool or skill of a package, as a person reads it. */
export interface ForAgentsRow {
  /** The tool's id in its package, or the skill's name. */
  id: string;
  /** The tool's label, or the skill's name, which is code. */
  name: string;
  description: string;
  chip: ForAgentsChip;
}

/** The tools of *pkg*, in its manifest's order, then its skills; none for a
 *  package with neither. */
export function forAgentsRows(pkg: Pick<PackagePayload, "tools" | "skills">): ForAgentsRow[] {
  return [
    ...(pkg.tools ?? []).map(({ id, label, description, effect }): ForAgentsRow => ({
      id, name: label, description, chip: effect === "change" ? "Changes" : "Reads",
    })),
    ...(pkg.skills ?? []).map(({ name, description }): ForAgentsRow => ({
      id: name, name, description, chip: "Skill",
    })),
  ];
}

/** Who holds what *rows* list, worded for what they are. */
export function whoHoldsForAgents(rows: ForAgentsRow[]): string {
  const count = (chip: ForAgentsChip) => rows.filter((row) => row.chip === chip).length;
  const changes = count("Changes");
  const skills = count("Skill");
  const everyAgents = [
    count("Reads") > 0 ? (changes > 0 ? "the tools that read" : "its tools") : null,
    skills > 0 ? (skills > 1 ? "the skills" : "the skill") : null,
  ].filter((part): part is string => part !== null);
  return [
    everyAgents.length > 0
      ? `Every agent on a dataflow that uses this package has ${everyAgents.join(", and ")}.`
      : null,
    changes > 0
      ? "A tool that changes goes only to agents that change dataflows, and what it does has an Undo."
      : null,
  ].filter((sentence): sentence is string => sentence !== null).join(" ");
}
