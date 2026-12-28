/**
 * An agent's details say which package a tool is from, and what its dataflow's
 * packages add.
 *
 * A tool of a package the agent's manifest names reads "Check a network of
 * lines from Networks", and the package's name opens the package's details
 * over the agent's, read from the Node Catalog. Under the list, an agent that
 * changes dataflows also holds a package's tools, and any other agent with a
 * chat those that read.
 */
import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";

jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: { readDefinition: jest.fn(() => new Promise(() => {})) },
}));
jest.mock("../../api/llmConfigsApi", () => ({
  llmConfigsApi: { listing: jest.fn(() => new Promise(() => {})) },
}));
jest.mock("../../services/agents/skillsApi", () => ({
  skillsApi: { agentSkills: jest.fn(() => new Promise(() => {})) },
}));

const mockCatalog = jest.fn();
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: {
    catalog: () => mockCatalog(),
    getDefaults: jest.fn(() => new Promise(() => {})),
    packageFunctions: jest.fn(() => new Promise(() => {})),
  },
}));

import { AgentDetailModal } from "../../components/agents/catalog/AgentDetailModal";

const NETWORKS = { dirName: "test.networks@1", name: "Networks" };
const TOOLS = [
  { id: "dataflow.read", label: "Read the dataflow" },
  { id: "test.networks/check", label: "Check a network of lines", package: NETWORKS },
  { id: "view.select", label: "Select in a chart or map" },
];
const ALL = "On a dataflow that uses a package, also that package's tools.";
const READS = "On a dataflow that uses a package, also that package's tools that read.";

const agentWith = (given: Record<string, unknown>) => ({
  id: "agent.test.fixer", version: "1.0.0", dirName: "agent.test.fixer@1", name: "Fixer", category: "canvas",
  purpose: "Mends networks.", capabilities: [], hooks: ["canvas"],
  provenance: { publisher: "tests", trust: "imported" }, imported: false, installedInProject: false,
  published: false, publishable: false, scope: "browse", requiresAgents: [], modes: [], tools: TOOLS, ...given,
}) as never;

/** The agent's details, open; answers its Tools section and what closes them. */
function openDetails(given: Record<string, unknown> = {}) {
  const onClose = jest.fn();
  render(<AgentDetailModal agent={agentWith(given)} onClose={onClose} />);
  const section = screen.getByRole("heading", { name: "Tools", level: 3 }).closest("section") as HTMLElement;
  return { section, onClose };
}

beforeEach(() => mockCatalog.mockReset());

it("says which package a tool is from, and names none for Curio's own", () => {
  const { section } = openDetails();
  expect(within(section).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Read the dataflow", "Check a network of lines from Networks", "Select in a chart or map",
  ]);
  expect(within(section).getAllByRole("button").map((button) => button.textContent)).toEqual(["Networks"]);
});

it("opens the package's details over the agent's, and Escape closes the package's alone", async () => {
  mockCatalog.mockResolvedValue({ packages: [{
    ...NETWORKS, packageId: "test.networks", major: 1, version: "1.0.0", publisher: "Tests", description: "",
    license: "MIT", permissions: [], dependencies: { packages: {}, python: {}, js: {} }, templates: [],
    lineage: null, familyKey: NETWORKS.dirName, channel: "stable", modules: [], skills: [],
    tools: [{ id: "check", label: "Check a network of lines", description: "Finds them", effect: "read" }],
  }] });
  const { section, onClose } = openDetails();
  fireEvent.click(within(section).getByRole("button", { name: "Networks" }));
  const details = await screen.findByRole("dialog", { name: "Package details" });
  expect(within(details).getByText("For agents (1)")).toBeInTheDocument();
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Package details" })).toBeNull());
  expect(screen.getByRole("dialog", { name: "Agent details" })).toBeInTheDocument();
  expect(onClose).not.toHaveBeenCalled();
});

it.each([
  ["the catalog does not list it", () => mockCatalog.mockResolvedValue({ packages: [] }),
    "The details of Networks are not available."],
  ["the catalog cannot be read", () => mockCatalog.mockRejectedValue(new Error("the server is gone")),
    "the server is gone"],
])("says so when %s", async (_what, answer, said) => {
  answer();
  const { section } = openDetails();
  fireEvent.click(within(section).getByRole("button", { name: "Networks" }));
  expect(await within(section).findByRole("alert")).toHaveTextContent(said);
  expect(screen.queryByRole("dialog", { name: "Package details" })).toBeNull();
});

it.each([
  ["all of them, to an agent that changes dataflows", "all", ALL],
  ["those that read, to any other with a chat", "reads", READS],
  ["nothing, for an agent with no chat", null, null],
  ["nothing, for a card that does not say", undefined, null],
])("says what a dataflow's packages add: %s", (_what, packageTools, said) => {
  const { section } = openDetails({ packageTools, tools: [] });
  expect(within(section).getByText("None")).toBeInTheDocument();
  const line = within(section).queryByText(/^On a dataflow that uses a package/);
  expect(line?.textContent ?? null).toBe(said);
});
