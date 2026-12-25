/**
 * A saved output has the name of the node that made it, so what three copies of
 * one example save would read the same. Each says the dataflow it comes from,
 * by the name that dataflow has now, in place of its store folder: on the Data
 * Catalog drawer's card, on the row of the list beside the canvas, on the
 * catalog page's card and in the details beside the cards. Every copy of a
 * dataflow has the same name, so what would still read the same says the day
 * and the time it was saved.
 */
import React from "react";
import { render, screen } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";

jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => [], setNodes: jest.fn(), setCenter: jest.fn() }),
  useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));
jest.mock("../../registry/packageRegistryBootstrap", () => ({ refreshPackageRegistry: jest.fn() }));
let mockProjectId: string | null = null;
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: mockProjectId,
    outputs: [],
    nodes: [],
    defaultSaveOutputDataset: false,
    pendingInstalls: [],
  }),
}));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../providers/datasetCatalog", () => ({
  useDatasetCatalogDrawer: () => ({ openDatasetCatalogDrawer: jest.fn() }),
}));
jest.mock("../../providers/DatasetPaletteContext", () => ({
  useDatasetPalette: () => ({ datasetRevealId: null, setDatasetRevealId: jest.fn() }),
}));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { factoryCapabilities: jest.fn(() => Promise.resolve({ catalogPublish: false })) },
}));
jest.mock("../../components/datasets/catalog/DatasetConnectionBadge", () => ({
  DatasetConnectionBadge: () => null,
}));
jest.mock("../../pages/dataCatalog/DataCatalogGeoPreview", () => ({ DataCatalogGeoPreview: () => null }));
jest.mock("../../utils/saveOutputDataset", () => ({ buildSaveableLiveOutputs: () => undefined }));

let mockListing: unknown[] = [];
jest.mock("../../services/datasetCatalog", () => {
  const actual = jest.requireActual("../../services/datasetCatalog");
  return {
    ...actual,
    useDatasetCatalog: () => ({
      items: mockListing,
      facets: { format: { json: mockListing.length }, origin: { computed: mockListing.length } },
      loading: false,
      refreshing: false,
      error: null,
      reload: jest.fn(),
      importDataset: jest.fn(),
    }),
    useDatasetImport: () => ({ importing: false, importFile: jest.fn() }),
    prefetchDatasetCatalog: jest.fn(),
    datasetCatalogApi: {
      ...actual.datasetCatalogApi,
      listDatasetDefaults: jest.fn(() => Promise.resolve({ datasets: [] })),
    },
  };
});

import { DatasetCard } from "../../components/datasets/catalog/DatasetCard";
import { absoluteDate, relativeTime } from "../../components/datasets/catalog/datasetDetailHelpers";
import { DatasetsPaletteDropdown } from "../../components/menus/nodes/datasetPalette/DatasetsPaletteDropdown";
import { DataCatalogBrowse } from "../../pages/dataCatalog/DataCatalogBrowse";
import { DataCatalogBrowseDrawer } from "../../pages/dataCatalog/DataCatalogBrowseDrawer";
import { datasetLookAlikes, datasetSource, type DatasetCatalogItem } from "../../services/datasetCatalog";

const HERE = "0b8ff7b2-6d0f-4b0e-9e0f-0c9a4d2f1a00";
const COPY_NAME = "Tile2Net: a review of the West Loop's sidewalk map (copy)";
const FROM_A_COPY = `From ${COPY_NAME}`;
/** What each said before: its store folder, the same for all of them. */
const FOLDER = "computed.fixed-network@1";
const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

/** The fixed network a node of *dataflow* saved, that dataflow being called *name*. */
function saved(dataflow: string, name: string | null, over: Partial<DatasetCatalogItem> = {}): DatasetCatalogItem {
  return {
    id: `computed.${dataflow}.fixed-network`,
    title: "Sidewalk network, fixed",
    origin: "computed",
    format: "json",
    uri: `curio://datasets/computed.${dataflow}.fixed-network@1`,
    dirName: `computed.${dataflow}.fixed-network@1`,
    producerNodeId: "fixed-network",
    producerDataflowId: dataflow,
    fromDataflow: { id: dataflow, name, deleted: false },
    consumerNodeIds: [],
    tags: ["computed"],
    installed: true,
    updatedAt: minutesAgo(61),
    ...over,
  } as DatasetCatalogItem;
}

const first = saved("c8077fbd-010d-4f6f-b7e2-a99f5df87241", COPY_NAME, { updatedAt: minutesAgo(25) });
const second = saved("c8077fbd-010d-4f6f-b7e2-a99f5df87242", COPY_NAME, { updatedAt: minutesAgo(58) });
const other = saved("c8077fbd-010d-4f6f-b7e2-a99f5df87243", "West Loop, second reader");
const own = saved(HERE, COPY_NAME, { installed: false });
/** What someone published, or the shipped catalog holds: it never names a dataflow. */
const published = { ...first, id: "data.anas.fixed-network", origin: "hub", fromDataflow: null } as DatasetCatalogItem;

const texts = (elements: Iterable<Element>, ...selectors: string[]) =>
  Array.from(elements).map((element) => selectors.map((selector) => element.querySelector(selector)?.textContent));

afterEach(() => {
  mockListing = [];
  mockProjectId = null;
});

describe("datasetSource", () => {
  test("is the dataflow by the name it has now", () => {
    expect(datasetSource(first)).toBe(FROM_A_COPY);
  });

  test("says that the dataflow was deleted, with or without its name", () => {
    const gone = (name: string | null) => ({ fromDataflow: { id: "gone", name, deleted: true } });
    expect(datasetSource(gone("Sidewalks"))).toBe("From Sidewalks (deleted)");
    expect(datasetSource(gone(null))).toBe("From a deleted dataflow");
  });

  test("is none for a dataset no dataflow of the account saved, nor for what the dataflow at hand saved", () => {
    expect(datasetSource(published)).toBeNull();
    expect(datasetSource(own, HERE)).toBeNull();
    expect(datasetSource(own)).toBe(FROM_A_COPY);
  });
});

describe("datasetLookAlikes", () => {
  test("are the outputs of one name from dataflows of one name, and no others", () => {
    expect([...datasetLookAlikes([first, second, other, published])]).toEqual([first.id, second.id]);
    expect([...datasetLookAlikes([first, other, published])]).toEqual([]);
  });

  test("what the dataflow at hand saved shows its folder there, so nothing reads as it does", () => {
    expect([...datasetLookAlikes([first, own], HERE)]).toEqual([]);
    expect([...datasetLookAlikes([first, own])]).toEqual([first.id, own.id]);
  });
});

describe("where a saved output is listed", () => {
  test("the drawer's card: on a line of its own, its folder gone from the line above", () => {
    const { container, rerender } = render(
      <DatasetCard dataset={first} isInstalled={false} busy={false} onInstall={jest.fn()} />,
    );
    expect(screen.getByText(FROM_A_COPY)).toBeInTheDocument();
    const meta = () => container.querySelector(".cardMetaText")?.textContent;
    expect(meta()).toBe(`JSON · v1 · ${relativeTime(first.updatedAt)}`);

    rerender(<DatasetCard dataset={first} isInstalled={false} busy={false} onInstall={jest.fn()} exactTime />);
    expect(meta()).toBe(`JSON · v1 · ${absoluteDate(first.updatedAt)}`);
  });

  test("a card of no dataflow of the account's keeps its folder", () => {
    const { container } = render(
      <DatasetCard dataset={published} isInstalled={false} busy={false} onInstall={jest.fn()} />,
    );
    expect(container.querySelector(".cardMetaText")).toHaveTextContent(`JSON · v1 · ${FOLDER} · `);
    expect(container).not.toHaveTextContent("From ");
  });

  test("the list beside the canvas: another dataflow's names it, the open one's own stay as they are", () => {
    mockProjectId = HERE;
    mockListing = [first, second, other, own];
    const { container } = render(<DatasetsPaletteDropdown open setOpen={jest.fn()} />);
    expect(texts(container.querySelectorAll("[data-dataset-id]"), ".datasetRowId", ".rowMetaText")).toEqual([
      [FROM_A_COPY, absoluteDate(first.updatedAt)],
      [FROM_A_COPY, absoluteDate(second.updatedAt)],
      ["From West Loop, second reader", relativeTime(other.updatedAt)],
      [FOLDER, relativeTime(own.updatedAt)],
    ]);
  });

  test("the catalog's page: on each card, with the day and the time on the two that read the same", async () => {
    mockListing = [first, second, other, published];
    const { container } = render(
      <MemoryRouter>
        <DataCatalogBrowse />
      </MemoryRouter>,
    );
    await screen.findByRole("complementary", { name: "Filter datasets" });
    expect(texts(container.querySelectorAll("article[data-dataset-id]"), ".publisher", ".metaRight")).toEqual([
      [FROM_A_COPY, absoluteDate(first.updatedAt)],
      [FROM_A_COPY, absoluteDate(second.updatedAt)],
      ["From West Loop, second reader", relativeTime(other.updatedAt)],
      [FOLDER, relativeTime(published.updatedAt)],
    ]);
  });

  test("the details beside the cards say it too", () => {
    render(
      <DataCatalogBrowseDrawer
        dataset={first}
        publishingId={null}
        catalogPublishAllowed={false}
        onPublish={jest.fn()}
        onUnpublish={jest.fn()}
        onAddToAllProjects={jest.fn()}
        onRemoveFromAllProjects={jest.fn()}
        onClose={jest.fn()}
        onViewDetails={jest.fn()}
      />,
    );
    expect(screen.getByText(FROM_A_COPY)).toBeInTheDocument();
  });
});
