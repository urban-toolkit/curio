/**
 * The Agent Catalog page draws an agent's ids as code, as #1657 draws code:
 * each marked `data-curio-code` and set in the code font's token, words in
 * Rubik and code in Source Code Pro. Step 5.12 of the agent chat plan, from
 * the dev check of 0.17.450 (ci-reports/font-and-hand-on-dev-1129, side
 * finding 1): the page's card printed `agent.id` in a plain span, so its ids
 * and tags drew in Rubik, while the agent's details dialog marks its
 * capability ids as code.
 *
 * - The card: the agent's id. Its tags, the agent's category and the kinds it
 *   attaches to, are words, as the Agents palette's hook pills and the
 *   dialog's Category and Attaches to rows are (#1657). The id gives way
 *   before the card's edge, cut with an ellipsis, the whole of it in Curio's
 *   tooltip: "agent.curio.dataflow-builder" is about 185 px in the code font
 *   at 11 px, and a card's row about 155 px at its narrowest (review of #1666,
 *   round 2).
 * - The drawer beside the grid: the agent's id, and its tags, which are its
 *   capability ids. Another catalog's drawer keeps its tags as words.
 * - The details dialog: the identifier, beside the capability ids it marks.
 *
 * The marks are read from a render, the fonts from the stylesheets on disk:
 * identity-obj-proxy turns every CSS-module class into its own name under
 * Jest, so a render cannot tell which font a class sets.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom";

const mockBundle: { manifest: Record<string, unknown>; prompts: Record<string, string> } = {
  manifest: {},
  prompts: {},
};
jest.mock("../../services/agents/agentsApi", () => ({
  agentsApi: { readDefinition: jest.fn(() => Promise.resolve(mockBundle)) },
}));
jest.mock("../../api/llmConfigsApi", () => ({
  llmConfigsApi: { listing: jest.fn(() => new Promise(() => {})) },
}));
// The dialog's Skills section reads the agent's skills: it stays loading here.
jest.mock("../../services/agents/skillsApi", () => ({
  skillsApi: { agentSkills: jest.fn(() => new Promise(() => {})) },
}));

import { AgentCatalogBrowseCard } from "../../pages/agents/AgentCatalogBrowseCard";
import { AgentCatalogBrowseDrawer } from "../../pages/agents/AgentCatalogBrowseDrawer";
import { CatalogBrowseDrawerBody } from "../../pages/catalog/CatalogBrowseDrawerBody";
import { AgentDetailModal } from "../../components/agents/catalog/AgentDetailModal";

const SRC = path.resolve(__dirname, "../..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");

/** The Dataset Finder as the catalog lists it, cut down. */
const AGENT = {
  id: "agent.curio.dataset-finder", version: "1.0.0", dirName: "agent.curio.dataset-finder@1",
  name: "Dataset Finder", category: "data", purpose: "Finds a dataset for a node.",
  capabilities: ["dataset.discover", "dataset.select"], hooks: ["node", "canvas"],
  provenance: { publisher: "curio", trust: "built-in" }, imported: false,
  installedInProject: false, published: false, publishable: false, scope: "browse",
  requiresAgents: [], inCatalog: true,
} as never;

/** The class a page sets code in, by its stylesheet: what each mark below wears. */
const CODE_CLASS = "codeText";

/** Whether *element* is drawn as code: marked, and wearing the class that sets the code font. */
function expectCode(element: Element) {
  expect(element).toHaveAttribute("data-curio-code", "true");
  expect(element.className.split(/\s+/)).toContain(CODE_CLASS);
}

/** The rule of *selector* in the stylesheet *file*, its body. */
function rule(file: string, selector: string): string {
  const css = read(file);
  const at = css.search(new RegExp(`^\\${selector}\\s*\\{`, "m"));
  expect(at).toBeGreaterThanOrEqual(0);
  return css.slice(at, css.indexOf("}", at));
}

describe("the Agent Catalog page draws an agent's ids as code", () => {
  test("its card draws the agent's id as code", () => {
    render(<AgentCatalogBrowseCard agent={AGENT} selected={false} onSelect={jest.fn()} onViewDetails={jest.fn()} />);
    expectCode(screen.getByText("agent.curio.dataset-finder"));
  });

  test("its card draws its tags as words, as the palette's hook pills and the dialog's rows are", () => {
    const { container } = render(
      <AgentCatalogBrowseCard agent={AGENT} selected={false} onSelect={jest.fn()} onViewDetails={jest.fn()} />,
    );
    const chips = Array.from(container.querySelectorAll('[data-curio-tag-chip="true"]'));
    expect(chips.map((chip) => chip.textContent)).toEqual(["data", "hook: node", "hook: canvas"]);
    for (const chip of chips) {
      expect(chip).not.toHaveAttribute("data-curio-code");
      expect(chip.className.split(/\s+/)).not.toContain(CODE_CLASS);
    }
  });

  test("its card's id gives way before the card's edge, cut with an ellipsis, the whole id in Curio's tooltip", () => {
    render(<AgentCatalogBrowseCard agent={AGENT} selected={false} onSelect={jest.fn()} onViewDetails={jest.fn()} />);
    const id = screen.getByText("agent.curio.dataset-finder");
    expect(id).toHaveAttribute("data-tooltip", "agent.curio.dataset-finder");
    expect(id).not.toHaveAttribute("title");
    expect(id.className.split(/\s+/)).toEqual(expect.arrayContaining(["metaRight", "metaClipped"]));
    const clipped = rule("pages/catalog/CatalogBrowseLayout.module.css", ".metaRight.metaClipped");
    for (const declaration of [
      /display:\s*block;/, /flex-shrink:\s*1;/, /min-width:\s*0;/, /overflow:\s*hidden;/,
      /text-overflow:\s*ellipsis;/, /white-space:\s*nowrap;/,
    ]) {
      expect(clipped).toMatch(declaration);
    }
  });

  test("its drawer draws the agent's id, and its capability ids, as code", () => {
    render(
      <AgentCatalogBrowseDrawer
        agent={AGENT}
        busyCoord={null}
        catalogPublishAllowed={false}
        onImport={jest.fn()}
        onRemoveImport={jest.fn()}
        onPublish={jest.fn()}
        onUnpublish={jest.fn()}
        onClose={jest.fn()}
      />,
    );
    expectCode(screen.getByText("agent.curio.dataset-finder"));
    expectCode(screen.getByText("dataset.discover"));
    expectCode(screen.getByText("dataset.select"));
  });

  test("its details dialog draws the identifier as code, as it draws capability ids", () => {
    render(<AgentDetailModal agent={AGENT} onClose={jest.fn()} />);
    const identifier = screen.getByText("Identifier").nextElementSibling as HTMLElement;
    expect(identifier).toHaveTextContent("agent.curio.dataset-finder");
    const id = within(identifier).getByText("agent.curio.dataset-finder");
    expect(id).toHaveAttribute("data-curio-code", "true");
    expect(id.className.split(/\s+/)).toContain("identifier");
  });

  test("each class it marks code with sets the code font's token", () => {
    expect(rule("pages/catalog/CatalogBrowseLayout.module.css", `.${CODE_CLASS}`)).toMatch(
      /font-family:\s*var\(--curio-font-mono\);/,
    );
    expect(rule("components/agents/catalog/AgentDetailModal.module.css", ".identifier")).toMatch(
      /font-family:\s*var\(--curio-font-mono\);/,
    );
  });

  test("another catalog's drawer keeps its tags as words", () => {
    render(
      <CatalogBrowseDrawerBody
        kind="dataset"
        headerTitle="Dataset details"
        onClose={jest.fn()}
        hero={null}
        title="Chicago Neighborhoods"
        badges={null}
        subtitle="curio"
        metaLeft="1 file"
        metaRight=""
        fresh={false}
        infoLabel="Dataset info"
        infoRows={[]}
        tags={["boundaries", "chicago"]}
      />,
    );
    for (const tag of ["boundaries", "chicago"]) {
      expect(screen.getByText(tag)).not.toHaveAttribute("data-curio-code");
    }
  });
});
