import { renderHook, act } from "@testing-library/react";

// ── Mock the drawer hook's collaborators ──────────────────────────────────────
// Keep the datasetCatalog module REAL except for useDatasetCatalog, so the
// production notifyDatasetCatalogRefresh() + DATASET_CATALOG_REFRESH_EVENT are
// exercised end-to-end.
const mockImportDataset = jest.fn();
const mockCatalogReload = jest.fn(async () => {});
let mockCatalogItems: unknown[] = [];

jest.mock("../../services/datasetCatalog", () => {
  const actual = jest.requireActual("../../services/datasetCatalog");
  return {
    ...actual,
    useDatasetCatalog: () => ({
      items: mockCatalogItems,
      facets: { origin: {} },
      loading: false,
      refreshing: false,
      error: null,
      reload: mockCatalogReload,
      install: jest.fn(),
      uninstall: jest.fn(),
      importDataset: mockImportDataset,
    }),
  };
});

const mockShowToast = jest.fn();
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));

const mockSetDataflowDatasets = jest.fn();
jest.mock("../../providers/FlowProvider", () => ({
  useFlowContext: () => ({
    projectId: "flow-1",
    ensureProjectId: jest.fn(async () => "flow-1"),
    setDataflowDatasets: mockSetDataflowDatasets,
    outputs: [],
    nodes: [],
    defaultSaveOutputDataset: false,
    pendingInstalls: [],
    beginPendingInstall: jest.fn(),
    endPendingInstall: jest.fn(),
  }),
}));

jest.mock("../../utils/saveOutputDataset", () => ({
  buildSaveableLiveOutputs: jest.fn(() => []),
}));

import { useDatasetCatalogDrawer } from "../../components/datasets/catalog/useDatasetCatalogDrawer";
import {
  DATASET_CATALOG_REFRESH_EVENT,
  datasetCatalogApi,
} from "../../services/datasetCatalog";

type DrawerResult = { current: ReturnType<typeof useDatasetCatalogDrawer> };

/** Presses the confirm button on whatever dialog the drawer just raised
 *  (#196, #197), and waits for the action behind it. A no-op when the handler
 *  under test does not confirm, so one helper serves every action. */
async function acceptPendingConfirm(result: DrawerResult): Promise<void> {
  const pending = result.current.confirmAction;
  if (!pending) return;
  await act(async () => {
    await pending.run();
  });
}

describe("useDatasetCatalogDrawer.onPickImport", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogItems = [];
  });

  it("registers a standalone catalog item and fans out a refresh without attaching to the dataflow", async () => {
    mockImportDataset.mockResolvedValueOnce({
      id: "imported-1",
      title: "Imported.csv",
      origin: "imported",
      format: "csv",
    });
    const refreshSpy = jest.fn();
    window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);

    const file = new File(["a,b\n1,2"], "Imported.csv", { type: "text/csv" });
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));

    await act(async () => {
      await result.current.onPickImport(file);
    });

    expect(mockImportDataset).toHaveBeenCalledWith(file);
    // Register-only: import must NOT attach the dataset to the open dataflow.
    expect(mockSetDataflowDatasets).not.toHaveBeenCalled();
    expect(refreshSpy).toHaveBeenCalledTimes(1);
    // With the way into what was just registered, like every dataset toast.
    expect(mockShowToast).toHaveBeenCalledWith(
      "Registered Imported.csv in the Data Catalog.",
      "success",
      { action: expect.objectContaining({ label: "View details" }) },
    );

    window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);
  });

  it("does not fan out a refresh when the import fails", async () => {
    mockImportDataset.mockRejectedValueOnce(new Error("boom"));
    const refreshSpy = jest.fn();
    window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);

    const file = new File(["x"], "bad.csv", { type: "text/csv" });
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));

    await act(async () => {
      await result.current.onPickImport(file);
    });

    expect(refreshSpy).not.toHaveBeenCalled();
    expect(mockShowToast).toHaveBeenCalledWith("boom", "error");

    window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);
  });

  it.each(["chicago.pbf", "chicago.osm.pbf", "CHICAGO.OSM.PBF"])(
    "sends OSM PBF (%s) through the importer and reports the per-layer count",
    async (name) => {
      mockImportDataset.mockResolvedValueOnce({
        id: "imported-osm",
        title: `${name} (points)`,
        origin: "imported",
        format: "parquet",
        importedDatasetCount: 3,
      });
      const refreshSpy = jest.fn();
      window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);

      const file = new File(["<binary>"], name, { type: "application/octet-stream" });
      const { result } = renderHook(() => useDatasetCatalogDrawer(true));

      await act(async () => {
        await result.current.onPickImport(file);
      });

      // .pbf is a real importable format now (backend converts it to one
      // GeoParquet dataset per OSM layer).
      expect(mockImportDataset).toHaveBeenCalledWith(file);
      expect(refreshSpy).toHaveBeenCalledTimes(1);
      expect(mockShowToast).toHaveBeenCalledWith(
        `Registered 3 datasets from ${name} in the Data Catalog.`,
        "success",
      );

      window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);
    },
  );

  // The words and the warning of a Discovery add that left something out
  // ("a download that kept only some of its files says how many could not
  // be fetched" in discoveryDownloadToast.test.tsx), from the same function,
  // landedToast.
  it.each([
    ["of several layers", 3, "Registered 3 datasets from chicago.gpkg in the Data Catalog"],
    ["of one layer", undefined, "Registered chicago.gpkg in the Data Catalog"],
  ])("names the layers an import left out, after its sentence, as a warning (%s)", async (_case, count, said) => {
    const note = "the layer lookup could not be read and was left out";
    mockImportDataset.mockResolvedValueOnce({
      id: "imported.xchicago",
      title: "chicago",
      origin: "imported",
      format: "parquet",
      importedDatasetCount: count,
      layersLeftOut: ["lookup"],
      note,
    });
    const file = new File(["<binary>"], "chicago.gpkg", { type: "application/octet-stream" });
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));

    await act(async () => {
      await result.current.onPickImport(file);
    });

    if (count) {
      expect(mockShowToast).toHaveBeenCalledWith(`${said}; ${note}.`, "warning");
    } else {
      expect(mockShowToast).toHaveBeenCalledWith(`${said}; ${note}.`, "warning", {
        action: expect.objectContaining({ label: "View details" }),
      });
    }
    expect(mockShowToast).toHaveBeenCalledTimes(1);
  });
});

describe("useDatasetCatalogDrawer.onInstall (OSM group)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogReload.mockResolvedValue(undefined);
    mockCatalogItems = [];
  });

  it("installs each member layer (not the synthetic group id) and records real refs", async () => {
    const installSpy = jest
      .spyOn(datasetCatalogApi, "installToDataflow")
      .mockImplementation(async (_flow, datasetId) => ({
        id: datasetId,
        title: datasetId,
        origin: "imported",
        format: "parquet",
        dirName: `${datasetId}@1`,
        uri: `curio://datasets/${datasetId}@1`,
        consumerNodeIds: [],
        tags: [],
        updatedAt: "2026-01-01T00:00:00Z",
        installed: true,
      }) as never);

    const group = {
      id: "osm.xdeadbeef",
      title: "back_bay",
      origin: "imported" as const,
      format: "osm" as const,
      uri: "curio://osm/osm.xdeadbeef",
      consumerNodeIds: [],
      tags: ["osm", "bundle"],
      updatedAt: "2026-01-01T00:00:00Z",
      groupLayerIds: ["imported.xaaa", "imported.xbbb"],
    };

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onInstall(group as never);
    });
    // The Data catalog confirms an add now (#196), so accept it.
    await acceptPendingConfirm(result);

    // Added each real layer, never the synthetic group id.
    expect(installSpy).toHaveBeenCalledTimes(2);
    const installedIds = installSpy.mock.calls.map((c) => c[1]);
    expect(installedIds).toEqual(["imported.xaaa", "imported.xbbb"]);
    expect(installedIds).not.toContain("osm.xdeadbeef");
    // dataflowDatasets got the real per-layer refs (so a later save won't drop them).
    expect(mockSetDataflowDatasets).toHaveBeenCalled();
    expect(mockShowToast).toHaveBeenCalledWith(
      "Added 2 layers from back_bay to this project.",
      "success",
      { action: expect.objectContaining({ label: "View details" }) },
    );

    installSpy.mockRestore();
  });
});

describe("useDatasetCatalogDrawer refresh flow (#178)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogReload.mockResolvedValue(undefined);
    mockCatalogItems = [];
  });

  it("reloads the catalog exactly ONCE per action (self-listener answers the event)", async () => {
    const installSpy = jest
      .spyOn(datasetCatalogApi, "installToDataflow")
      .mockResolvedValue({
        id: "imported.xaaa",
        title: "One",
        origin: "imported",
        format: "csv",
        dirName: "imported.xaaa@1",
        uri: "curio://datasets/imported.xaaa@1",
        consumerNodeIds: [],
        tags: [],
        updatedAt: "2026-01-01T00:00:00Z",
        installed: true,
      } as never);
    const refreshSpy = jest.fn();
    window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);

    const dataset = {
      id: "imported.xaaa",
      title: "One",
      origin: "imported" as const,
      format: "csv" as const,
      consumerNodeIds: [],
      tags: [],
      updatedAt: "2026-01-01T00:00:00Z",
    };
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onInstall(dataset as never);
    });
    await acceptPendingConfirm(result);

    // One event dispatched; the hook's own listener performed the single
    // bust-cache reload — no direct reload from the handler.
    expect(refreshSpy).toHaveBeenCalledTimes(1);
    expect(mockCatalogReload).toHaveBeenCalledTimes(1);
    // Called with nothing: wholesale invalidation happens in
    // notifyDatasetCatalogRefresh, so the reload has no key left to bust.
    expect(mockCatalogReload).toHaveBeenCalledWith();

    window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);
    installSpy.mockRestore();
  });

  // onInstall above is the worked example; the other four handlers follow the
  // same shape (notify, never reload directly) and each could regress alone.
  const dataset = {
    id: "imported.xbbb",
    title: "Two",
    origin: "imported" as const,
    format: "csv" as const,
    dirName: "imported.xbbb@1",
    consumerNodeIds: [],
    tags: [],
    updatedAt: "2026-01-01T00:00:00Z",
  };

  it.each([
    ["onUninstall", "uninstallFromDataflow", { id: dataset.id }],
    ["onPublish", "publishDataset", { id: dataset.id }],
    ["onUnpublish", "unpublishDataset", { id: dataset.id }],
    ["onDelete", "deleteDataset", { id: dataset.id, deleted: true, removedFrom: [] }],
  ])("%s reloads the catalog exactly once", async (handler, apiMethod, resolved) => {
    const apiSpy = jest
      .spyOn(datasetCatalogApi, apiMethod as never)
      .mockResolvedValue(resolved as never);
    const usageSpy = jest
      .spyOn(datasetCatalogApi, "datasetUsage")
      .mockResolvedValue([] as never);
    const refreshSpy = jest.fn();
    window.addEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await (result.current as never as Record<string, (d: unknown) => Promise<void>>)[
        handler
      ](dataset);
    });
    // onUnpublish and onDelete raise a confirmation first (#197); onUninstall
    // and onPublish act straight away. Accept whichever is pending.
    await acceptPendingConfirm(result);

    expect(apiSpy).toHaveBeenCalled();
    expect(refreshSpy).toHaveBeenCalledTimes(1);
    expect(mockCatalogReload).toHaveBeenCalledTimes(1);
    // Called with nothing: wholesale invalidation happens in
    // notifyDatasetCatalogRefresh, so the reload has no key left to bust.
    expect(mockCatalogReload).toHaveBeenCalledWith();

    window.removeEventListener(DATASET_CATALOG_REFRESH_EVENT, refreshSpy);
    usageSpy.mockRestore();
    apiSpy.mockRestore();
  });
});

// A layer group's card names no dataset of the store: its Delete and its
// Remove's question take each of its layers, as its Add to project adds each
// (onInstall above).
const groupLayerNames = ["parcels", "lots", "lookup"];
const group = {
  id: "gpkg.xdeadbeef",
  title: "chicago",
  origin: "imported" as const,
  format: "gpkg" as const,
  uri: "curio://gpkg/gpkg.xdeadbeef",
  consumerNodeIds: [],
  tags: ["gpkg", "geopackage"],
  updatedAt: "2026-01-01T00:00:00Z",
  installed: true,
  groupLayerIds: ["imported.xaaa", "imported.xbbb", "imported.xccc"],
  groupLayers: ["imported.xaaa", "imported.xbbb", "imported.xccc"].map((id, at) => ({
    id,
    title: `chicago (${groupLayerNames[at]})`,
    uri: `curio://datasets/${id}@1`,
    format: "parquet" as const,
    layerName: groupLayerNames[at],
  })),
};

/** This dataflow's refs to the group's layers and to one other dataset, as
 *  the drawer's last change to the refs leaves them. */
function refsLeft(): unknown {
  const [update] = mockSetDataflowDatasets.mock.calls.at(-1)!;
  return update(
    ["imported.xaaa", "imported.xbbb", "imported.xccc", "imported.xother"].map((datasetId) => ({ datasetId })),
  );
}

describe("useDatasetCatalogDrawer.onDelete confirm dialog (#177)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogReload.mockResolvedValue(undefined);
    mockCatalogItems = [];
  });

  const dataset = {
    id: "computed.flow-1.n1",
    title: "Knowledge Graph",
    origin: "computed" as const,
    format: "json" as const,
    dirName: "computed.flow-1.n1@1",
    producerNodeId: "n1",
    consumerNodeIds: [],
    consumerNodeCount: 5,
    tags: [],
    updatedAt: "2026-01-01T00:00:00Z",
  };

  it("warns with the affected-DATAFLOW count from /usage, not consumerNodeCount", async () => {
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([
      { dataflowId: "a", dataflowName: "A", nodeCount: 0, nodes: [] },
      { dataflowId: "b", dataflowName: "B", nodeCount: 2, nodes: [] },
      { dataflowId: "c", dataflowName: "C", nodeCount: 0, nodes: [] },
    ] as never);
    const deleteSpy = jest
      .spyOn(datasetCatalogApi, "deleteDataset")
      .mockResolvedValue({ id: dataset.id, deleted: true, removedFrom: ["a", "b", "c"] });
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(dataset as never);
    });

    // The usage prefetch resolves BEFORE the dialog opens, so the body is
    // complete the moment it appears (#177 copy, now in the modal).
    const confirmMessage = String(result.current.confirmAction?.body ?? "");
    expect(usageSpy).toHaveBeenCalledWith(dataset.id);
    // The every-dataflow scope is stated whether or not usage resolved.
    expect(confirmMessage).toContain("every dataflow that uses it");
    expect(confirmMessage).toContain("used in 3 dataflows");
    expect(confirmMessage).toContain("consumed by 2 nodes");
    // The old wording keyed on consumerNodeCount is gone.
    expect(confirmMessage).not.toContain("referenced by 5 nodes");

    await acceptPendingConfirm(result);
    expect(deleteSpy).toHaveBeenCalledWith(dataset.id);

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });

  it("says a node's saved output is the dataflow's result, which goes with it", async () => {
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([] as never);
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete({ ...dataset, producerDataflowName: "Trips by hour" } as never);
    });

    expect(String(result.current.confirmAction?.body ?? "")).toContain(
      "It holds the saved result of Knowledge Graph in Trips by hour; " +
        "that node opens with no result until it runs again.",
    );

    usageSpy.mockRestore();
  });

  it("says nothing of a node's result for a dataset no node made", async () => {
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([] as never);
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete({
        ...dataset, id: "user.trees", origin: "user", producerNodeId: undefined, dirName: "user.trees@1",
      } as never);
    });

    expect(String(result.current.confirmAction?.body ?? "")).not.toContain("saved result");

    usageSpy.mockRestore();
  });

  it("falls back to the node-count wording when the usage lookup fails", async () => {
    const usageSpy = jest
      .spyOn(datasetCatalogApi, "datasetUsage")
      .mockRejectedValue(new Error("offline"));
    const deleteSpy = jest
      .spyOn(datasetCatalogApi, "deleteDataset")
      .mockResolvedValue({ id: dataset.id, deleted: true, removedFrom: [] });
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(dataset as never);
    });

    const body = String(result.current.confirmAction?.body ?? "");
    expect(body).toContain("referenced by 5 nodes");
    // ...and the scope sentence survives the fallback path, which is the case
    // where the user knows least about the blast radius.
    expect(body).toContain("every dataflow that uses it");

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });

  it("reports a partial delete honestly and keeps the row (#173)", async () => {
    // The backend verifies the rmtree actually emptied the directory and
    // reports `deleted: false` with the survivors in `failedDirs` when a locked
    // file keeps it alive. The row must stay visible and the toast must be an
    // error: claiming success here strands a dataset the user thinks is gone.
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([]);
    const deleteSpy = jest.spyOn(datasetCatalogApi, "deleteDataset").mockResolvedValue({
      id: dataset.id,
      deleted: false,
      removedFrom: [],
      failedDirs: ["computed.flow-1.n1@1"],
    } as never);

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(dataset as never);
    });
    await acceptPendingConfirm(result);

    expect(deleteSpy).toHaveBeenCalledWith(dataset.id);
    const [message, level] = mockShowToast.mock.calls.at(-1)!;
    expect(level).toBe("error");
    expect(String(message)).toContain("Could not fully delete");
    expect(String(message)).toContain(dataset.title);
    // No success toast slipped out alongside it.
    expect(mockShowToast).not.toHaveBeenCalledWith(
      expect.stringContaining("Deleted "),
      "success",
    );

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });

  it("still reloads the catalog after a partial delete", async () => {
    // Refs were stripped even though the directory survived, so the listing is
    // stale either way and must be refetched.
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([]);
    const deleteSpy = jest.spyOn(datasetCatalogApi, "deleteDataset").mockResolvedValue({
      id: dataset.id,
      deleted: false,
      removedFrom: [],
      failedDirs: ["computed.flow-1.n1@1"],
    } as never);

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(dataset as never);
    });
    await acceptPendingConfirm(result);

    // Called with nothing: wholesale invalidation happens in
    // notifyDatasetCatalogRefresh, so the reload has no key left to bust.
    expect(mockCatalogReload).toHaveBeenCalledWith();

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });

  it("does not delete when the dialog is dismissed", async () => {
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([]);
    const deleteSpy = jest.spyOn(datasetCatalogApi, "deleteDataset");

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(dataset as never);
    });

    // The dialog is up but never confirmed — dismissing it must delete nothing.
    expect(result.current.confirmAction).not.toBeNull();
    act(() => result.current.dismissConfirm());
    expect(result.current.confirmAction).toBeNull();
    expect(deleteSpy).not.toHaveBeenCalled();

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });

  it("deletes each layer of a layer group's card by its own id, after a question that counts each dataflow and node once", async () => {
    const usage: Record<string, unknown[]> = {
      "imported.xaaa": [
        { dataflowId: "a", dataflowName: "A", nodeCount: 1, nodes: [{ nodeId: "n1" }] },
        { dataflowId: "b", dataflowName: "B", nodeCount: 1, nodes: [{ nodeId: "n2" }] },
      ],
      "imported.xbbb": [
        { dataflowId: "b", dataflowName: "B", nodeCount: 2, nodes: [{ nodeId: "n2" }, { nodeId: "n3" }] },
      ],
    };
    const removedFrom: Record<string, string[]> = { "imported.xaaa": ["a", "b"], "imported.xbbb": ["b"] };
    const usageSpy = jest
      .spyOn(datasetCatalogApi, "datasetUsage")
      .mockImplementation(async (id) => (usage[id] ?? []) as never);
    const deleteSpy = jest
      .spyOn(datasetCatalogApi, "deleteDataset")
      .mockImplementation(async (id) => ({ id, deleted: true, removedFrom: removedFrom[id] ?? [] }));

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(group as never);
    });

    // Each layer's usage, as a single dataset's is read: dataflow B and its
    // node n2, which use two of them, count once.
    expect(usageSpy.mock.calls.map((call) => call[0])).toEqual(group.groupLayerIds);
    expect(String(result.current.confirmAction?.body ?? "")).toContain(
      "It is used in 2 dataflows (consumed by 3 nodes); its references there will be removed.",
    );

    await acceptPendingConfirm(result);

    expect(deleteSpy.mock.calls.map((call) => call[0])).toEqual(group.groupLayerIds);
    expect(mockShowToast).toHaveBeenCalledWith(
      "Deleted chicago from your Data Catalog (removed from 2 projects).",
      "success",
    );
    expect(refsLeft()).toEqual([{ datasetId: "imported.xother" }]);
    expect(mockCatalogReload).toHaveBeenCalledTimes(1);

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });

  it.each([
    ["keeps a file in use", "Could not fully delete chicago: some of its files are still in use. Close anything using them and try again."],
    ["is refused", "This dataset cannot be deleted now."],
  ])("stops at a layer of a group's card whose delete %s, says why, and lets the layers deleted before it go", async (how, words) => {
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([]);
    const deleteSpy = jest.spyOn(datasetCatalogApi, "deleteDataset").mockImplementation(async (id) => {
      if (id !== "imported.xbbb") return { id, deleted: true, removedFrom: [] };
      if (how === "is refused") throw new Error(words);
      return { id, deleted: false, removedFrom: [], failedDirs: [`${id}@1`] };
    });

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onDelete(group as never);
    });
    await acceptPendingConfirm(result);

    // The third layer is never sent; the first is gone from this dataflow,
    // and the listing is read again once.
    expect(deleteSpy.mock.calls.map((call) => call[0])).toEqual(["imported.xaaa", "imported.xbbb"]);
    expect(mockShowToast.mock.calls.at(-1)).toEqual([words, "error"]);
    expect(mockShowToast).not.toHaveBeenCalledWith(expect.stringContaining("Deleted "), "success");
    expect(refsLeft()).toEqual(
      ["imported.xbbb", "imported.xccc", "imported.xother"].map((datasetId) => ({ datasetId })),
    );
    expect(mockCatalogReload).toHaveBeenCalledTimes(1);

    usageSpy.mockRestore();
    deleteSpy.mockRestore();
  });
});

describe("useDatasetCatalogDrawer.onUninstall on a layer group's card", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogItems = [];
  });

  /** The usage row of the dataflow *dataflowId*, one node of which uses the layer. */
  const row = (dataflowId: string) => ({
    dataflowId,
    dataflowName: dataflowId,
    nodeCount: 1,
    nodes: [{ nodeId: "n1" }],
    codeOnly: false,
  });

  // Each case: the layers another dataflow uses, then what the question says
  // under its first line and its confirm button.
  const cases: Array<[string, string[], string, string]> = [
    [
      "no other dataflow uses any of its layers",
      [],
      "No other dataflow uses it, so the uploaded file is also deleted from your Data Catalog.",
      "Remove and delete",
    ],
    [
      "another dataflow uses one of its layers",
      ["imported.xbbb"],
      "No other dataflow uses its layers parcels and lookup, so they are also deleted from your Data Catalog. " +
        "Its other layers stay in your Data Catalog and in any other dataflow using them.",
      "Remove and delete",
    ],
    [
      "another dataflow uses two of its layers",
      ["imported.xaaa", "imported.xbbb"],
      "No other dataflow uses its layer lookup, so it is also deleted from your Data Catalog. " +
        "Its other layers stay in your Data Catalog and in any other dataflow using them.",
      "Remove and delete",
    ],
    [
      "another dataflow uses each of its layers",
      ["imported.xaaa", "imported.xbbb", "imported.xccc"],
      "The dataset stays in your Data Catalog and in any other dataflow using it.",
      "Remove",
    ],
  ];

  it.each(cases)("asks the usage of each layer when %s, and says what its Remove deletes", async (_when, usedElsewhere, words, label) => {
    // This dataflow uses each layer; the backend deletes a layer's upload
    // when no other dataflow uses it.
    const usageSpy = jest
      .spyOn(datasetCatalogApi, "datasetUsage")
      .mockImplementation(async (id) => [row("flow-1"), ...(usedElsewhere.includes(id) ? [row("flow-2")] : [])] as never);

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onUninstall(group as never);
    });

    expect(new Set(usageSpy.mock.calls.map((call) => call[0]))).toEqual(new Set(group.groupLayerIds));
    expect(String(result.current.confirmAction?.body ?? "")).toBe(`Remove chicago from this project?\n\n${words}`);
    expect(result.current.confirmAction?.confirmLabel).toBe(label);

    usageSpy.mockRestore();
  });
});

describe("useDatasetCatalogDrawer.onUninstall when the server answers an error", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogReload.mockResolvedValue(undefined);
    mockCatalogItems = [];
  });

  it("shows the server's words, as an Add to project does, and reads the listing again", async () => {
    // A Remove whose dataflow's list no longer holds the dataset, and whose
    // row SQLite could not write now: the server says it was removed, which
    // the listing, read again, shows.
    const words =
      "The dataset was removed from this dataflow, but the dataflow's updated date could not be written now: " +
      "disk I/O error.";
    const uninstallSpy = jest
      .spyOn(datasetCatalogApi, "uninstallFromDataflow")
      .mockRejectedValue(new Error(words));
    const usageSpy = jest.spyOn(datasetCatalogApi, "datasetUsage").mockResolvedValue([] as never);
    const dataset = {
      id: "imported.xddd",
      title: "Stops",
      origin: "imported" as const,
      format: "csv" as const,
      dirName: "imported.xddd@1",
      consumerNodeIds: [],
      tags: [],
      updatedAt: "2026-01-01T00:00:00Z",
    };

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onUninstall(dataset as never);
    });
    await acceptPendingConfirm(result);

    expect(uninstallSpy).toHaveBeenCalledWith("flow-1", dataset.id);
    expect(mockShowToast.mock.calls).toEqual([[words, "error"]]);
    expect(mockCatalogReload).toHaveBeenCalledTimes(1);

    usageSpy.mockRestore();
    uninstallSpy.mockRestore();
  });
});

describe("useDatasetCatalogDrawer.onPublish when the server answers an error", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogReload.mockResolvedValue(undefined);
    mockCatalogItems = [];
  });

  it("shows the server's words and reads the listing again, which shows what the publish did", async () => {
    // A publish whose entry went into the Data Catalog, and whose mark of it
    // in this dataflow's list could not be written now: the server says it
    // is published, which the listing, read again, shows. The dataflow's
    // refs stay as the server left them.
    const words =
      "Street Trees is published, but this dataflow's list of its datasets could not be updated now: " +
      "No space left on device.";
    const publishSpy = jest.spyOn(datasetCatalogApi, "publishDataset").mockRejectedValue(new Error(words));

    const { result } = renderHook(() => useDatasetCatalogDrawer(true));
    await act(async () => {
      await result.current.onPublish("imported.xeee");
    });

    expect(publishSpy).toHaveBeenCalledWith("imported.xeee", expect.objectContaining({ dataflowId: "flow-1" }));
    expect(mockShowToast.mock.calls).toEqual([[words, "error"]]);
    expect(mockCatalogReload).toHaveBeenCalledTimes(1);
    expect(mockSetDataflowDatasets).not.toHaveBeenCalled();

    publishSpy.mockRestore();
  });
});

describe("useDatasetCatalogDrawer visible items (account-level computed)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCatalogItems = [];
  });

  const persistedComputed = {
    id: "computed.flow-1.n1",
    title: "Knowledge Graph",
    origin: "computed" as const,
    format: "json" as const,
    // A persisted account-store dataset has a real store folder.
    dirName: "computed.flow-1.n1@1",
    uri: "curio://datasets/computed.flow-1.n1@1",
    producerNodeId: "n1",
    consumerNodeIds: [],
    tags: ["computed", "json"],
    updatedAt: "2026-01-01T00:00:00Z",
    installed: false,
  };
  const ephemeralLiveOutput = {
    id: "computed.flow-1.n2",
    title: "1790000000000 Deadbeef.Json",
    origin: "computed" as const,
    format: "json" as const,
    // Session-only live output: no store folder yet.
    uri: "curio://outputs/1790000000000_deadbeef.json",
    path: "1790000000000_deadbeef.json",
    producerNodeId: "n2",
    consumerNodeIds: [],
    tags: ["computed", "json"],
    updatedAt: "2026-01-01T00:00:00Z",
    installed: false,
  };

  it("shows a persisted-but-not-installed computed dataset and drops the ephemeral live output", () => {
    mockCatalogItems = [persistedComputed, ephemeralLiveOutput];
    const { result } = renderHook(() => useDatasetCatalogDrawer(true));

    act(() => result.current.setTab("computed"));

    const shownIds = result.current.items.map((i) => i.id);
    expect(shownIds).toContain("computed.flow-1.n1"); // account-level asset, available
    expect(shownIds).not.toContain("computed.flow-1.n2"); // ephemeral, dropped
    // The persisted computed dataset is shown as available, not installed.
    const shown = result.current.items.find((i) => i.id === "computed.flow-1.n1");
    expect(shown?.installed).not.toBe(true);
    expect(result.current.tabComputedCount).toBe(1);
  });
});
