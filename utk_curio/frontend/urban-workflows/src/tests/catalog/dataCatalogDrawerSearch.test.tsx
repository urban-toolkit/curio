/**
 * The search of the Data Catalog's drawer is the server's (`?q=`), which finds
 * a dataset by the words typed, in any order, in its title, its description,
 * its tags and the rest of what it says. The drawer lists what the server
 * found, each tab its own part of it, and never matches the search again: read
 * as one piece of text, it is in no dataset.
 */
import { act, renderHook, waitFor } from "@testing-library/react";

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: "a-dataflow",
    ensureProjectId: async () => "a-dataflow",
    setDataflowDatasets: () => undefined,
    outputs: [],
    nodes: [],
    defaultSaveOutputDataset: false,
    pendingInstalls: [],
    beginPendingInstall: () => undefined,
    endPendingInstall: () => undefined,
  }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: () => undefined }),
}));
jest.mock("../../components/apiSettings/useHostedGuest", () => ({
  useHostedGuest: () => false,
  hostedGuestSignInNote: (action: string) => `Sign in to ${action}.`,
}));
jest.mock("../../utils/saveOutputDataset", () => ({ buildSaveableLiveOutputs: () => undefined }));

import { useDatasetCatalogDrawer } from "../../components/datasets/catalog/useDatasetCatalogDrawer";
import {
  datasetCatalogApi,
  invalidateDatasetCatalogCache,
  type DatasetCatalogQuery,
  type DatasetCatalogResponse,
} from "../../services/datasetCatalog";

const SEARCH = "Chicago neighborhood boundaries";

const dataset = (id: string, title: string, description: string, installed: boolean) => ({
  id,
  title,
  description,
  origin: "imported",
  format: "geojson",
  dirName: `${id}@1`,
  installed,
  consumerNodeIds: [],
  tags: [],
  updatedAt: "2027-01-01T00:00:00Z",
});
const NEIGHBORHOODS = dataset(
  "data.cityofchicago.neighborhoods",
  "Chicago Neighborhoods",
  "Boundary polygons for Chicago's 98 neighborhoods",
  true,
);
const AREAS = dataset("data.utk.chicago-community-areas", "Chicago Community Areas", "Neighborhood boundary lines", false);
const TREES = dataset("imported.xtrees", "Street trees", "", true);

let listCatalog: jest.SpyInstance;

beforeEach(() => {
  invalidateDatasetCatalogCache();
  listCatalog = jest.spyOn(datasetCatalogApi, "listCatalog").mockImplementation(async (query: DatasetCatalogQuery = {}) => ({
    items: query.search === SEARCH ? [NEIGHBORHOODS, AREAS] : [NEIGHBORHOODS, AREAS, TREES],
    facets: { origin: { source_node: 0, computed: 0, imported: 0, hub: 0 }, format: {} },
  }) as unknown as DatasetCatalogResponse);
});

afterEach(() => listCatalog.mockRestore());

describe("a search typed in the Data Catalog drawer", () => {
  it("lists what the server found by its words, in each tab", async () => {
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    const titles = () => result.current.items.map((item) => item.title);
    await waitFor(() => expect(titles()).toEqual(["Chicago Neighborhoods", "Chicago Community Areas", "Street trees"]));

    act(() => result.current.setSearch(SEARCH));

    await waitFor(() => expect(titles()).toEqual(["Chicago Neighborhoods", "Chicago Community Areas"]));
    expect(listCatalog).toHaveBeenLastCalledWith(expect.objectContaining({ search: SEARCH }));

    act(() => result.current.setTab("installed"));

    await waitFor(() => expect(titles()).toEqual(["Chicago Neighborhoods"]));
  });
});
