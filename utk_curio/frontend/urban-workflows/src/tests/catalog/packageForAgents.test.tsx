/**
 * What a package gives Curio's agents, in the two windows a person reads it in.
 *
 * Its details list its tools, then its skills, under "For agents (n)", after
 * its nodes and before its modules: each one's name, what it does, and a chip,
 * Reads, Changes or Skill. A line under them says who holds them, worded for
 * what the package has. A skill's name opens the skill's details over the
 * package's. The review before a package is added lists the same names and
 * chips above its dependencies, and says where a package's tools run. A
 * package with neither shows nothing in either.
 */
import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";

const mockCard = jest.fn();
jest.mock("../../services/agents/skillsApi", () => ({
  skillsApi: {
    card: (name: string) => mockCard(name),
    read: (name: string) => Promise.resolve({ name, text: "What a sound network is.", files: [], pictures: [] }),
  },
}));

jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: {
    getDefaults: jest.fn(() => new Promise(() => {})),
    download: jest.fn(),
    packageFunctions: jest.fn(() => new Promise(() => {})),
  },
}));

import {
  InstallPermissionsDialog,
  InstallPermissionsModal,
} from "../../components/packages/publishing/InstallPermissionsDialog";
import { PackageDetailModal } from "../../components/packages/publishing/PackageDetailModal";
import { forAgentsRows, whoHoldsForAgents, type PackagePayload } from "../../services/packages";

const CHECK = {
  id: "check", label: "Check a network of lines", effect: "read",
  description: "Finds the places where the lines a map draws do not join, by kind",
} as const;
const FIX = {
  id: "fix", label: "Fix a network of lines", effect: "change",
  description: "Mends those places, as edits in the Map Editor that feeds the map",
} as const;
const SKILL = { name: "sound-networks", description: "What a sound network is, and which places are no mistake" };

function packageOf(given: Partial<PackagePayload>): PackagePayload {
  return {
    packageId: "test.networks", major: 1, version: "1.0.0", name: "Networks", publisher: "Tests",
    description: "", license: "MIT", permissions: [], dirName: "test.networks@1", lineage: null,
    familyKey: "test.networks@1", channel: "stable", modules: ["networks"],
    dependencies: { packages: {}, python: { shapely: ">=2.1" }, js: {} },
    templates: [{ id: "test.networks/check@1", templateId: "check-node", label: "Check Network", category: "computation" }],
    ...given,
  } as unknown as PackagePayload;
}

const BOTH = packageOf({ tools: [CHECK, FIX], skills: [SKILL] });

const card = (given: Record<string, unknown> = {}) => ({
  name: SKILL.name, description: SKILL.description, files: [], behaviors: [], features: [], nodeKinds: [],
  core: false, source: "package", agents: [], package: { id: "test.networks@1", name: "Networks" }, ...given,
});

const openDetails = (pkg: PackagePayload, onClose = jest.fn()) => {
  render(<PackageDetailModal pkg={pkg} inAllProjects={false} isPublished onClose={onClose} />);
  return onClose;
};

/** The section the package's details give its agents' things, or null. */
const forAgents = () => document.querySelector<HTMLElement>('[data-curio-for-agents="true"]');

const rowsOf = (section: HTMLElement) =>
  within(section).getAllByRole("listitem").map((row) => Array.from(row.children, (cell) => cell.textContent));

beforeEach(() => mockCard.mockReset());

describe("a package's details", () => {
  it("lists its tools, then its skills, after its nodes and before its modules, and who holds them", () => {
    openDetails(BOTH);
    const titles = screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);
    expect(titles).toEqual([
      "Package info", "Nodes in this package (1)", "For agents (3)", "Modules (1)", "Dependencies",
    ]);
    const section = forAgents() as HTMLElement;
    expect(rowsOf(section)).toEqual([
      [CHECK.label, CHECK.description, "Reads"],
      [FIX.label, FIX.description, "Changes"],
      [SKILL.name, SKILL.description, "Skill"],
    ]);
    expect(
      within(section).getByText(
        "Every agent on a dataflow that uses this package has the tools that read, and the skill. A tool that " +
          "changes goes only to agents that change dataflows, and what it does has an Undo.",
      ),
    ).toBeInTheDocument();
    // A skill's name is code, and a tool's is words.
    expect(section.querySelectorAll('[data-curio-code="true"]')).toHaveLength(1);
    expect(section.querySelector("[title]")).toBeNull();
  });

  it("has no such section for a package with neither, and for a payload that says nothing of them", () => {
    openDetails(packageOf({ tools: [], skills: [] }));
    expect(forAgents()).toBeNull();
    openDetails(packageOf({}));
    expect(forAgents()).toBeNull();
  });

  it("opens a skill's details over the package's, and Escape closes the skill's alone", async () => {
    mockCard.mockResolvedValue(card());
    const onClose = openDetails(BOTH);
    fireEvent.click(screen.getByRole("button", { name: SKILL.name }));
    expect(await screen.findByRole("dialog", { name: "Skill details" })).toBeInTheDocument();
    expect(mockCard).toHaveBeenCalledWith(SKILL.name);
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Skill details" })).toBeNull());
    expect(screen.getByRole("dialog", { name: "Package details" })).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it.each([
    ["no skill by that name", null],
    ["a skill of Curio's by that name", card({ source: "curio", package: null })],
    ["another package's", card({ package: { id: "test.other@1", name: "Other" } })],
  ])("says so when the account sees %s", async (_what, found) => {
    mockCard.mockResolvedValue(found);
    openDetails(BOTH);
    fireEvent.click(screen.getByRole("button", { name: SKILL.name }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`The details of ${SKILL.name} are not available.`);
    expect(screen.queryByRole("dialog", { name: "Skill details" })).toBeNull();
  });
});

describe("who holds them, in words", () => {
  const EVERY = "Every agent on a dataflow that uses this package has";
  const CHANGES = "A tool that changes goes only to agents that change dataflows, and what it does has an Undo.";
  const other = { ...SKILL, name: "other" };
  it.each([
    ["a skill alone", {}, [SKILL], `${EVERY} the skill.`],
    ["several skills", {}, [SKILL, other], `${EVERY} the skills.`],
    ["tools that read alone", { tools: [CHECK] }, [], `${EVERY} its tools.`],
    ["tools that read and skills", { tools: [CHECK] }, [SKILL, other], `${EVERY} its tools, and the skills.`],
    ["tools of both kinds", { tools: [CHECK, FIX] }, [], `${EVERY} the tools that read. ${CHANGES}`],
    ["a tool that changes alone", { tools: [FIX] }, [], CHANGES],
    ["a tool that changes and a skill", { tools: [FIX] }, [SKILL], `${EVERY} the skill. ${CHANGES}`],
  ])("%s", (_what, tools, skills, said) => {
    expect(whoHoldsForAgents(forAgentsRows({ ...tools, skills }))).toBe(said);
  });
});

describe("the review before a package is added", () => {
  const RUNS = "The tools run on this Curio's server, as the package's nodes do, and get none of your keys.";
  const review = (pkg: PackagePayload, Review = InstallPermissionsDialog) => {
    render(<Review pkg={pkg} conflicts={[]} busy={false} onCancel={jest.fn()} onConfirm={jest.fn()} />);
    return document.querySelector<HTMLElement>("[data-curio-add-review]") as HTMLElement;
  };

  it.each([
    ["over the page", InstallPermissionsDialog],
    ["in the chat", InstallPermissionsModal],
  ])("lists them in short, above the dependencies, %s", (_where, Review) => {
    const shown = review(BOTH, Review as typeof InstallPermissionsDialog);
    const section = within(shown).getByText("For agents").parentElement as HTMLElement;
    expect(rowsOf(section)).toEqual([
      [CHECK.label, "Reads"], [FIX.label, "Changes"], [SKILL.name, "Skill"],
    ]);
    expect(within(section).getByText(RUNS)).toBeInTheDocument();
    const dependencies = within(shown).getByText("Dependencies");
    expect(section.compareDocumentPosition(dependencies) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // Nothing to open here: the review is where the person decides.
    expect(within(section).queryByRole("button")).toBeNull();
  });

  it("says where tools run only for a package that has tools", () => {
    const section = within(review(packageOf({ tools: [], skills: [SKILL] }))).getByText("For agents").parentElement;
    expect(rowsOf(section as HTMLElement)).toEqual([[SKILL.name, "Skill"]]);
    expect(screen.queryByText(RUNS)).toBeNull();
  });

  it("is as it was for a package with neither", () => {
    expect(within(review(packageOf({ tools: [], skills: [] }))).queryByText("For agents")).toBeNull();
  });
});
