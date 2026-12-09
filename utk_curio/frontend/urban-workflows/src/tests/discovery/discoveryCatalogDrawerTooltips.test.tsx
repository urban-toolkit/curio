/**
 * The tooltips of the canvas's Discovery Catalog drawer.
 *
 * A failed load's Retry shows only ↻, so hovering it says Retry, as the Node
 * and Model Catalog pages' Retry does. A source card's two pictures, the small
 * glyph in its band and the source's mark, open their tooltips to the right,
 * as the other drawers' card pictures do: above, they lay over the search
 * field once the list had scrolled. A search result's source tag and the icon
 * in it ask for no side, as on main, so theirs open above: to the right, the
 * tag's would lie over the start of its row's link on some rows. The
 * Discovery page's cards and results keep theirs above too
 * (DiscoveryCatalogBrowse.test.tsx).
 *
 * The drawer's shell, header, search row, source cards and result rows are
 * real. The catalog, the search's answer and what a source adds are mocked,
 * as in discoveryCatalogDrawerPin.test.tsx.
 */
import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import type { DiscoveryResource, DiscoverySourceRow } from "../../services/discoveryCatalog";

let mockCatalog: {
  data: { sources: DiscoverySourceRow[] };
  loading: boolean;
  error: string | null;
  reload: () => void;
} = { data: { sources: [] }, loading: false, error: null, reload: () => undefined };
let mockSearch: {
  data: { sources: unknown[]; resources: DiscoveryResource[] };
  loading: boolean;
  searched: boolean;
} = { data: { sources: [], resources: [] }, loading: false, searched: false };
jest.mock("../../services/discoveryCatalog", () => ({
  ...jest.requireActual("../../services/discoveryCatalog"),
  useDiscoveryCatalog: () => mockCatalog,
  useDiscoverySearch: () => mockSearch,
}));
jest.mock("../../pages/discovery/useDiscoveryAcquisition", () => ({
  useDiscoveryAcquisition: () => ({ jobs: {}, start: jest.fn(), cancel: jest.fn(), dismiss: jest.fn() }),
}));
jest.mock("../../pages/discovery/DiscoverySourceDetail", () => ({ DiscoverySourceBody: () => null }));
jest.mock("../../pages/discovery/DiscoverySourceDetailModal", () => ({ DiscoverySourceDetailModal: () => null }));
jest.mock("../../components/datasets/catalog/datasetDetailsContext", () => ({
  useDatasetDetails: () => ({ openDatasetDetails: jest.fn() }),
}));
jest.mock("../../providers/modelCatalog", () => ({
  useModelCatalogDrawer: () => ({ openModelCatalogDrawer: jest.fn() }),
}));

import { DiscoveryCatalogDrawer } from "../../components/discovery/catalog/DiscoveryCatalogDrawer";
import { getAllByTooltip, getByTooltip } from "../_support/tooltips";

const ICON = "/api/discovery/sources/source.b.portal@1/icon";

function source(over: Partial<DiscoverySourceRow> = {}): DiscoverySourceRow {
  return {
    sourceId: "source.a.portal",
    dirName: "source.a.portal@1",
    name: "Alpha Portal",
    version: "1.0.0",
    description: "Alpha datasets.",
    publisher: "Alpha City",
    homepage: null,
    license: "",
    tags: ["alpha"],
    iconUrl: null,
    provider: "socrata",
    baseUrl: "https://alpha.example",
    auth: {
      mode: "public", required: false, usesToken: false,
      secretId: null, present: false, helpUrl: null,
    },
    capabilities: {
      search: true, describe: true, download: true,
      formats: ["csv", "geojson"], maxDownloadBytes: 67108864,
    },
    kind: "portal",
    resources: [],
    createdAt: null,
    updatedAt: null,
    ...over,
  };
}

/** A search's answer for one resource, of Alpha unless told otherwise. */
function resource(over: Partial<DiscoveryResource> = {}): DiscoveryResource {
  return {
    sourceId: "source.a.portal",
    sourceName: "Alpha Portal",
    resourceId: "alpha-bikes",
    name: "Bike Routes",
    description: "",
    publisher: "Alpha City",
    formats: ["geojson"],
    updatedAt: null,
    landingUrl: null,
    sizeHint: null,
    acquirable: true,
    alreadyHeldDatasetId: null,
    ...over,
  };
}

/** The drawer's card for one source. */
function card(dirName: string): HTMLElement {
  const el = document.querySelector(`[data-discovery-source="${dirName}"]`);
  if (!el) throw new Error(`no card for ${dirName}`);
  return el as HTMLElement;
}

/** The search results' row for one resource. */
function row(resourceId: string): HTMLElement {
  const el = document.querySelector(`[data-discovery-resource="${resourceId}"]`);
  if (!el) throw new Error(`no row for ${resourceId}`);
  return el as HTMLElement;
}

const renderDrawer = () =>
  render(<DiscoveryCatalogDrawer presented onRequestClose={jest.fn()} onExitComplete={jest.fn()} />);

beforeEach(() => {
  mockCatalog = { data: { sources: [] }, loading: false, error: null, reload: () => undefined };
  mockSearch = { data: { sources: [], resources: [] }, loading: false, searched: false };
  // A source's mark is fetched with the token and shown through an object
  // URL, neither of which jsdom has.
  (global as any).fetch = jest.fn().mockResolvedValue({
    ok: true,
    blob: () => Promise.resolve(new Blob(["png"], { type: "image/png" })),
  });
  (global as any).URL.createObjectURL = jest.fn(() => "blob:mark");
  (global as any).URL.revokeObjectURL = jest.fn();
});

test("a failed load's Retry says Retry on hover, as the Node and Model Catalog pages' does", () => {
  mockCatalog = { ...mockCatalog, error: "backend is down" };
  renderDrawer();
  expect(screen.getByText("backend is down")).toBeInTheDocument();
  expect(getByTooltip(document.body, "Retry")).toBe(screen.getByRole("button", { name: "Retry" }));
});

test("a source card's glyph and mark open their tooltips to the right, clear of the search field above the list", async () => {
  mockCatalog = {
    ...mockCatalog,
    data: {
      sources: [
        source(),
        source({ sourceId: "source.b.portal", dirName: "source.b.portal@1", name: "Beta Portal", iconUrl: ICON }),
      ],
    },
  };
  renderDrawer();
  // Alpha ships no mark, so the source glyph stands in for it; Beta's mark is
  // its image, once the fetch lands.
  await waitFor(() => expect(card("source.b.portal@1").querySelector("img")).not.toBeNull());
  expect(getByTooltip(card("source.a.portal@1"), "Source")).toHaveAttribute("data-tooltip-side", "right");
  expect(getByTooltip(card("source.a.portal@1"), "Alpha Portal")).toHaveAttribute("data-tooltip-side", "right");
  expect(getByTooltip(card("source.b.portal@1"), "Source")).toHaveAttribute("data-tooltip-side", "right");
  expect(getByTooltip(card("source.b.portal@1"), "Beta Portal")).toHaveAttribute("data-tooltip-side", "right");
});

test("during a search, a result's source tag and the icon in it ask for no side, as on main", async () => {
  mockCatalog = {
    ...mockCatalog,
    data: {
      sources: [
        source(),
        source({ sourceId: "source.b.portal", dirName: "source.b.portal@1", name: "Beta Portal", iconUrl: ICON }),
      ],
    },
  };
  mockSearch = {
    data: {
      sources: [],
      resources: [
        resource(),
        resource({ sourceId: "source.b.portal", sourceName: "Beta Portal", resourceId: "beta-bikes" }),
      ],
    },
    loading: false,
    searched: true,
  };
  renderDrawer();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "bike" } });
  // Alpha ships no mark, so the source glyph stands in for it in its tag;
  // Beta's mark is its image, once the fetch lands.
  await waitFor(() => expect(row("beta-bikes").querySelector("img")).not.toBeNull());
  // Each row's tag, and the picture in it, name the source, and ask for no
  // side, so their tooltips open above, the default.
  const alpha = getAllByTooltip(row("alpha-bikes"), "Alpha Portal");
  const beta = getAllByTooltip(row("beta-bikes"), "Beta Portal");
  expect(alpha).toHaveLength(2);
  expect(beta).toHaveLength(2);
  // Beta's picture is the loaded mark's frame, not the glyph that stood in.
  expect(beta[1].querySelector("img")).not.toBeNull();
  for (const named of [...alpha, ...beta]) expect(named).not.toHaveAttribute("data-tooltip-side");
});
