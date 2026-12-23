/**
 * A photo of map tiles reads "Endpoint" wherever the format of its dataset is
 * written, in the color of the sources, and has a row of its own under "By
 * format". The same photo downloaded whole stays a collection. What an editor
 * asks the owner of a dataflow for is named the same way.
 */
import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";

jest.mock("reactflow", () => ({
  useReactFlow: () => ({ getNodes: () => [], setNodes: jest.fn(), setCenter: jest.fn() }),
  useStoreApi: () => ({ getState: () => ({ getNodes: () => [], addSelectedNodes: jest.fn() }) }),
}));
jest.mock("../../registry/packageRegistryBootstrap", () => ({ refreshPackageRegistry: jest.fn() }));
jest.mock("../../providers/FlowProvider", () => ({ useFlowContext: () => ({ projectId: null }) }));
jest.mock("../../providers/ToastProvider", () => ({ useToastContext: () => ({ showToast: jest.fn() }) }));
jest.mock("../../services/packages/packagesApi", () => ({
  packagesApi: { factoryCapabilities: jest.fn(() => Promise.resolve({ catalogPublish: false })) },
}));
jest.mock("../../components/datasets/catalog/DatasetConnectionBadge", () => ({
  DatasetConnectionBadge: () => null,
}));
jest.mock("../../pages/dataCatalog/DataCatalogGeoPreview", () => ({ DataCatalogGeoPreview: () => null }));

const mockUseDatasetCatalog = jest.fn();
jest.mock("../../services/datasetCatalog", () => {
  const actual = jest.requireActual("../../services/datasetCatalog");
  return {
    ...actual,
    useDatasetCatalog: (query: { format?: string }) => mockUseDatasetCatalog(query),
    useDatasetImport: () => ({ importing: false, importFile: jest.fn() }),
    datasetCatalogApi: {
      ...actual.datasetCatalogApi,
      listDatasetDefaults: jest.fn(() => Promise.resolve({ datasets: [] })),
    },
  };
});

import { DatasetCard } from "../../components/datasets/catalog/DatasetCard";
import { DatasetRow } from "../../components/menus/nodes/datasetPalette/DatasetPaletteRows";
import { DataCatalogBrowse } from "../../pages/dataCatalog/DataCatalogBrowse";
import { DataCatalogBrowseCard } from "../../pages/dataCatalog/DataCatalogBrowseCard";
import { DataCatalogBrowseDrawer } from "../../pages/dataCatalog/DataCatalogBrowseDrawer";
import { requestEffect, type DatasetRequest } from "../../services/editorRequests";
import { photoDownloadedWhole, photoOfTiles } from "../_support/photoDatasets";

const PHOTOS = [
  ["a photo of map tiles", photoOfTiles(), "endpoint", "Endpoint"],
  ["a photo downloaded whole", photoDownloadedWhole(), "collection", "Collection"],
] as const;

describe.each(PHOTOS)("%s", (_what, dataset, key, label) => {
  it("reads its format on its card, and as its tag when it has none", () => {
    const { container } = render(
      <DataCatalogBrowseCard dataset={dataset} selected onSelect={jest.fn()} onViewDetails={jest.fn()} />,
    );
    expect(screen.getByText(label)).toHaveClass("cardFormatBadge");
    expect(container.querySelector("article")).toHaveClass(`card_${key}`);
    expect(container.querySelector(".cardStrip")).toHaveClass(`strip_${key}`);
    expect(container.querySelector("[data-curio-tag-row]")).toHaveTextContent(new RegExp(`^${key}$`));
  });

  it("reads it beside the cards, in the badge and in the Format row", () => {
    render(
      <DataCatalogBrowseDrawer
        dataset={dataset}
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
    const [badge, row] = screen.getAllByText(label);
    expect(badge).toHaveClass("drawerFormatBadge", `dfmt_${key}`);
    expect(row.previousElementSibling).toHaveTextContent("Format");
  });

  it("reads it on the canvas, on the drawer's card and on the palette's row", () => {
    const { container } = render(<DatasetCard dataset={dataset} isInstalled={false} busy={false} onInstall={jest.fn()} />);
    expect(screen.getByRole("button", { name: `View ${dataset.title} (${label}) details` })).toHaveClass(`avatar_${key}`);
    expect(container.querySelector(".cardMetaText")).toHaveTextContent(new RegExp(`^${label} · `));

    const row = render(<DatasetRow dataset={dataset} />);
    expect(within(row.container).getByText(label)).toHaveClass(`chip_${key}`);
  });
});

describe("the Data Catalog's rows by format", () => {
  it("counts the photos of map tiles on one of their own, which asks the listing for them", async () => {
    const listed = [photoOfTiles(), photoDownloadedWhole()];
    mockUseDatasetCatalog.mockReturnValue({
      items: listed,
      facets: { format: { collection: 1, endpoint: 1 }, origin: { imported: 2 } },
      loading: false,
      refreshing: false,
      error: null,
      reload: jest.fn(),
      importDataset: jest.fn(),
    });
    render(
      <MemoryRouter>
        <DataCatalogBrowse />
      </MemoryRouter>,
    );
    const rail = await screen.findByRole("complementary", { name: "Filter datasets" });
    const rows = Array.from(rail.querySelectorAll<HTMLElement>('[data-curio-rail-section="format"]'));
    expect(rows.map((row) => row.textContent)).toEqual(["Collection1", "Endpoint1"]);
    expect(rows[1].querySelector("[data-curio-rail-dot]")).toHaveClass("dot_endpoint");

    fireEvent.click(rows[1]);
    expect(mockUseDatasetCatalog).toHaveBeenLastCalledWith(expect.objectContaining({ format: "endpoint" }));
    expect(within(rail).getByRole("button", { name: /^Endpoint/ })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("an editor's request for a photo of map tiles", () => {
  const asked = {
    kind: "datasets",
    tool: "dataset.install",
    status: "pending",
    nodeIds: [],
    format: "collection",
    shownFormat: "endpoint",
  } as unknown as DatasetRequest;

  it("names an endpoint, and says nothing of files", () => {
    expect(requestEffect(asked, "owner")).toBe(
      "Applying copies this endpoint into your Data Catalog and adds it to this dataflow.",
    );
    expect(requestEffect(asked, "editor")).toBe(
      "Applying copies this endpoint into the Data Catalog of the dataflow's owner and adds it to this dataflow.",
    );
    expect(requestEffect({ ...asked, ownersOwn: true }, "owner")).toBe(
      "Applying adds this endpoint of your Data Catalog to this dataflow.",
    );
  });

  it("keeps a collection's words, those of a request that names no shown format too", () => {
    const words =
      "Applying copies this collection into your Data Catalog, its files with its index, and adds it to this dataflow.";
    expect(requestEffect({ ...asked, shownFormat: "collection" }, "owner")).toBe(words);
    expect(requestEffect({ ...asked, shownFormat: undefined }, "owner")).toBe(words);
  });
});
