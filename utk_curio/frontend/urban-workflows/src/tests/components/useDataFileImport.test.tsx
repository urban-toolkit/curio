/**
 * A file from the computer, dropped on the canvas or on a node, or picked
 * with a dataset widget's Choose file: imported into the Data Catalog as
 * Import dataset imports it, added to the open dataflow as Add to project adds
 * it, then handed on as the card it now is (useDataFileImport).
 */
import { act, renderHook } from "@testing-library/react";

const mockEnsureProjectId = jest.fn();
const mockSetDataflowDatasets = jest.fn();
const mockShowToast = jest.fn();
let mockHostedGuest = false;

jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    ensureProjectId: mockEnsureProjectId,
    setDataflowDatasets: mockSetDataflowDatasets,
  }),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));
jest.mock("../../components/apiSettings/useHostedGuest", () => ({
  ...jest.requireActual("../../components/apiSettings/useHostedGuest"),
  useHostedGuest: () => mockHostedGuest,
}));
jest.mock("../../services/datasetCatalog", () => ({
  ...jest.requireActual("../../services/datasetCatalog"),
  datasetCatalogApi: {
    importDataset: jest.fn(),
    getDataset: jest.fn(),
    installToDataflow: jest.fn(),
  },
}));

import { notImportableMessage, useDataFileImport } from "../../components/datasets/useDataFileImport";
import { datasetCatalogApi } from "../../services/datasetCatalog";

const mockApi = datasetCatalogApi as unknown as Record<"importDataset" | "getDataset" | "installToDataflow", jest.Mock>;

function item(id: string, overrides: Record<string, unknown> = {}) {
  return {
    id,
    title: id,
    origin: "imported",
    format: "csv",
    uri: `curio://datasets/${id}@1`,
    path: `/store/${id}@1/data/file.csv`,
    consumerNodeIds: [],
    updatedAt: "2026-10-26T00:00:00Z",
    tags: [],
    ...overrides,
  };
}

const csv = () => new File(["id,height\n1,10\n"], "trees.csv", { type: "text/csv" });

async function importing(files: File[]) {
  const { result } = renderHook(() => useDataFileImport());
  let out: unknown;
  await act(async () => {
    out = await result.current(files);
  });
  return out as { datasetId: string; groupLayers?: { id: string }[] } | null;
}

beforeEach(() => {
  jest.clearAllMocks();
  mockHostedGuest = false;
  mockEnsureProjectId.mockResolvedValue("df-1");
  mockApi.installToDataflow.mockImplementation(async (_df: string, id: string) => item(id));
});

test("a file is imported into the dataflow's account, added to the dataflow, and handed on as its card", async () => {
  mockApi.importDataset.mockResolvedValue(item("imported.xtrees", { title: "trees" }));

  const dataset = await importing([csv()]);

  expect(mockApi.importDataset).toHaveBeenCalledWith(expect.any(File), { dataflowId: "df-1" });
  expect(mockApi.installToDataflow).toHaveBeenCalledWith(
    "df-1", "imported.xtrees", expect.objectContaining({ id: "imported.xtrees" }), undefined,
  );
  expect(mockSetDataflowDatasets).toHaveBeenCalled();
  expect(dataset).toMatchObject({ datasetId: "imported.xtrees", title: "trees" });
  expect(mockShowToast).toHaveBeenCalledWith("Importing trees.csv into the Data Catalog...", "info");
});

test("a file of several layers is handed on as its group, each layer added to the dataflow", async () => {
  mockApi.importDataset.mockResolvedValue(item("imported.xbuildings", { groupId: "osm.x1a2b3c4d", format: "parquet" }));
  const layers = ["buildings", "roads"].map((layer) => ({
    id: `imported.x${layer}`,
    title: `manhattan (${layer})`,
    uri: `curio://datasets/imported.x${layer}@1`,
    path: `/store/imported.x${layer}@1/data/${layer}.parquet`,
    format: "parquet",
    layerName: layer,
  }));
  mockApi.getDataset.mockResolvedValue(
    item("osm.x1a2b3c4d", {
      title: "manhattan",
      format: "osm",
      path: null,
      groupLayerIds: layers.map((layer) => layer.id),
      groupLayers: layers,
    }),
  );

  const dataset = await importing([new File(["pbf"], "manhattan.osm.pbf")]);

  expect(mockApi.getDataset).toHaveBeenCalledWith("osm.x1a2b3c4d", { dataflowId: "df-1" });
  expect(mockApi.installToDataflow.mock.calls.map((call) => call[1])).toEqual([
    "imported.xbuildings",
    "imported.xroads",
  ]);
  expect(dataset?.datasetId).toBe("osm.x1a2b3c4d");
  expect(dataset?.groupLayers?.map((layer) => layer.id)).toEqual(["imported.xbuildings", "imported.xroads"]);
});

// The note of an import that left a layer out, in the words the server
// writes it (`mutations._left_out_note`).
const LEFT_OUT = "the layer lookup could not be read and was left out";

// A file of several layers lands as their group; one of a single layer kept,
// as that layer.
const LANDED_WITH_A_LAYER_LEFT_OUT: Array<[string, Record<string, unknown>, string]> = [
  ["of several layers", { groupId: "gpkg.x1a2b3c4d", importedDatasetCount: 2 }, "gpkg.x1a2b3c4d"],
  ["of one layer it kept", {}, "imported.xparcels"],
];

test.each(LANDED_WITH_A_LAYER_LEFT_OUT)(
  "a dropped file whose import left layers out names them in a warning as it lands (%s)",
  async (_case, answer, handedOn) => {
    mockApi.importDataset.mockResolvedValue(
      item("imported.xparcels", { format: "parquet", ...answer, layersLeftOut: ["lookup"], note: LEFT_OUT }),
    );
    const layers = ["parcels", "lots"].map((layer) => ({
      id: `imported.x${layer}`,
      title: `chicago (${layer})`,
      uri: `curio://datasets/imported.x${layer}@1`,
      path: `/store/imported.x${layer}@1/data/${layer}.parquet`,
      format: "parquet",
      layerName: layer,
    }));
    mockApi.getDataset.mockResolvedValue(
      item("gpkg.x1a2b3c4d", {
        title: "chicago",
        format: "gpkg",
        path: null,
        groupLayerIds: layers.map((layer) => layer.id),
        groupLayers: layers,
      }),
    );

    const dataset = await importing([new File(["gpkg"], "chicago.gpkg")]);

    expect(mockShowToast.mock.calls).toEqual([
      ["Importing chicago.gpkg into the Data Catalog...", "info"],
      [`Imported chicago.gpkg into the Data Catalog; ${LEFT_OUT}.`, "warning"],
    ]);
    expect(dataset?.datasetId).toBe(handedOn);
  },
);

// Any other import shows no toast of its own as it lands.
const LANDED_WHOLE: Array<[string, Record<string, unknown>]> = [
  ["names no layer", {}],
  ["names an empty list of layers", { layersLeftOut: [] }],
];

test.each(LANDED_WHOLE)(
  "a dropped file whose import %s left out shows no toast as it lands",
  async (_case, answer) => {
    mockApi.importDataset.mockResolvedValue(item("imported.xtrees", { title: "trees", ...answer }));

    const dataset = await importing([csv()]);

    expect(dataset).toMatchObject({ datasetId: "imported.xtrees" });
    expect(mockShowToast.mock.calls).toEqual([["Importing trees.csv into the Data Catalog...", "info"]]);
  },
);

test("one file at a time", async () => {
  const dataset = await importing([csv(), csv()]);

  expect(dataset).toBeNull();
  expect(mockApi.importDataset).not.toHaveBeenCalled();
  expect(mockShowToast).toHaveBeenCalledWith("Drop one file at a time.", "warning");
});

test("a file Import dataset does not take is refused before anything is sent", async () => {
  const dataset = await importing([new File(["x"], "budget.xlsx")]);

  expect(dataset).toBeNull();
  expect(mockEnsureProjectId).not.toHaveBeenCalled();
  expect(mockApi.importDataset).not.toHaveBeenCalled();
  expect(mockShowToast).toHaveBeenCalledWith(notImportableMessage("budget.xlsx"), "error");
});

test("a lone shapefile goes to the import, which says how to zip it", async () => {
  mockApi.importDataset.mockRejectedValue(new Error("A shapefile cannot be read from roads.shp alone."));

  const dataset = await importing([new File(["shp"], "roads.shp")]);

  expect(dataset).toBeNull();
  expect(mockApi.importDataset).toHaveBeenCalled();
  expect(mockShowToast).toHaveBeenCalledWith("A shapefile cannot be read from roads.shp alone.", "error");
});

function signInToasts(): string[] {
  return mockShowToast.mock.calls.map((call: unknown[]) => String(call[0])).filter((m) => m.startsWith("Sign in"));
}

test("a hosted guest's file on a dataflow it never saved goes into the dataflow made for it, as an account's", async () => {
  // The dataflow made for it is its own, kept until the server starts again.
  mockHostedGuest = true;
  mockEnsureProjectId.mockResolvedValue("df-new");
  mockApi.importDataset.mockResolvedValue(item("imported.xtrees", { title: "trees" }));

  const dataset = await importing([csv()]);

  expect(mockEnsureProjectId).toHaveBeenCalledTimes(1);
  expect(mockApi.importDataset).toHaveBeenCalledWith(expect.any(File), { dataflowId: "df-new" });
  expect(mockApi.installToDataflow).toHaveBeenCalledWith(
    "df-new", "imported.xtrees", expect.objectContaining({ id: "imported.xtrees" }), undefined,
  );
  expect(dataset).toMatchObject({ datasetId: "imported.xtrees", title: "trees" });
  expect(signInToasts()).toEqual([]);
});

test("a hosted guest's file whose dataflow could not be made is not imported, and no one is told to sign in", async () => {
  mockHostedGuest = true;
  mockEnsureProjectId.mockResolvedValue(null);

  const dataset = await importing([csv()]);

  expect(dataset).toBeNull();
  expect(mockApi.importDataset).not.toHaveBeenCalled();
  expect(signInToasts()).toEqual([]);
});
