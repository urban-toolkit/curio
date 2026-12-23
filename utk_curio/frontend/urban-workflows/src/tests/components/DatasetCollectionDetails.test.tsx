/**
 * A collection's details: what its files are, where they are, and Cache files
 * for a bucket's. A photo of map tiles says which tiles its service gives, how
 * many are here, and where a map asks for them. A table combined from a storage
 * source's files says so.
 */
import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import { MemoryRouter } from "react-router-dom";

jest.mock("../../utils/authApi", () => ({ apiFetch: jest.fn(), getToken: () => "tok" }));
jest.mock("../../utils/backendUrl", () => ({ backendUrl: () => "http://backend.test" }));
jest.mock("../../services/datasetLineage/useDatasetLineage", () => ({
  useDatasetLineage: jest.fn(() => ({
    datasetId: "c1",
    upstream: { generatingNode: null, sourceDatasets: [], origin: "imported", originLabel: "Imported" },
    downstream: { consumingNodes: [], consumingDataflows: [], derivedDatasets: [] },
    status: { hasLineage: false, hasUnresolvedReferences: false, isPartial: false },
  })),
}));
jest.mock("../../providers/ToastProvider", () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock("../../components/datasets/catalog/useDatasetResolvedSchema", () => ({
  useDatasetResolvedSchema: jest.fn(() => ({
    fields: [], geometryType: null, fetching: false, unsupportedMessage: null,
  })),
}));
jest.mock("../../components/datasets/catalog/DatasetSchemaPanel", () => ({
  DatasetSchemaPanel: () => <div data-testid="schema-panel" />,
}));
jest.mock("../../components/datasets/catalog/DatasetTablePreview", () => ({
  DatasetTablePreview: () => <div data-testid="table-preview" />,
}));
jest.mock("../../components/datasets/catalog/DatasetDataflowUsage", () => ({
  useDatasetDataflowUsage: () => [],
  DatasetDataflowUsageSection: () => null,
}));

import { DatasetDetailPanel } from "../../components/datasets/catalog/DatasetDetailPanel";
import type { DatasetCatalogItem } from "../../services/datasetCatalog";
import { photoDownloadedWhole, photoOfTiles } from "../_support/photoDatasets";

const { apiFetch } = require("../../utils/authApi") as { apiFetch: jest.Mock };

const block = {
  kind: "images" as const,
  sourceId: "source.example.bucket@1",
  sourceName: "Bucket",
  provider: "s3",
  resourceId: "pics",
  resource: "pics",
  path: "pics/*",
  fields: [],
  counts: { image: 2 },
  fileCount: 2,
  totalBytes: 4096,
  hasGps: true,
  probeErrors: 0,
  indexedAt: new Date().toISOString(),
  fingerprint: "f",
};

function item(over: Partial<DatasetCatalogItem> = {}): DatasetCatalogItem {
  return {
    id: "imported.xc1@1",
    title: "Pictures",
    origin: "imported",
    format: "collection",
    uri: "",
    path: "/x/data/index.parquet",
    consumerNodeIds: [],
    updatedAt: new Date().toISOString(),
    tags: [],
    collection: block,
    discoverySource: { sourceId: "source.example.bucket@1", sourceName: "Bucket", resourceId: "pics", fileCount: 2 },
    ...over,
  };
}

function status(over: Record<string, unknown> = {}) {
  return {
    datasetId: "imported.xc1@1",
    provider: "s3",
    local: false,
    fileCount: 2,
    totalBytes: 4096,
    cachedFiles: 0,
    cachedBytes: 0,
    samples: [{ fileId: "a".repeat(16), name: "x.jpg", kind: "image" }],
    ...over,
  };
}

async function renderPanel(dataset: DatasetCatalogItem) {
  await act(async () => {
    render(
      <MemoryRouter>
        <DatasetDetailPanel dataset={dataset} dataflowId={null} />
      </MemoryRouter>,
    );
  });
}

beforeEach(() => {
  apiFetch.mockReset();
  (global as any).fetch = jest.fn().mockResolvedValue({ ok: false, status: 404 });
});

describe("a collection's details", () => {
  it("says what the files are and where they were indexed from", async () => {
    apiFetch.mockResolvedValue(status());
    await renderPanel(item());
    expect(screen.getByText("Collection", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bucket" })).toHaveAttribute(
      "href",
      "/catalog/discovery/source.example.bucket%401",
    );
    expect(screen.getByText("2 images")).toBeInTheDocument();
    expect(screen.queryByText("Downloaded from")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export" })).toBeDisabled();
    expect(screen.getByText('curio_load_collection("imported.xc1@1")')).toBeInTheDocument();
  });

  it("draws its first files by id, with the token", async () => {
    apiFetch.mockResolvedValue(status());
    await renderPanel(item());
    expect((global as any).fetch).toHaveBeenCalledWith(
      `http://backend.test/api/datasets/imported.xc1%401/media/${"a".repeat(16)}?variant=thumb`,
      { headers: { Authorization: "Bearer tok" }, signal: expect.any(AbortSignal) },
    );
  });

  it("names each thumbnail in its tooltip: a drawn file by its name, one with no preview as such", async () => {
    // One file is drawn and one has no preview: both kinds of thumbnail.
    const { createObjectURL, revokeObjectURL } = (global as any).URL;
    (global as any).URL.createObjectURL = jest.fn(() => "blob:thumb");
    (global as any).URL.revokeObjectURL = jest.fn();
    (global as any).fetch = jest.fn((url: string) =>
      Promise.resolve(
        url.includes(`/media/${"a".repeat(16)}`)
          ? { ok: true, blob: () => Promise.resolve(new Blob(["jpg"], { type: "image/jpeg" })) }
          : { ok: false, status: 404 },
      ),
    );
    try {
      apiFetch.mockResolvedValue(
        status({
          samples: [
            { fileId: "a".repeat(16), name: "x.jpg", kind: "image" },
            { fileId: "b".repeat(16), name: "y.jpg", kind: "image" },
          ],
        }),
      );
      await renderPanel(item());
      await waitFor(() => expect(screen.getByRole("img", { name: "x.jpg" }).tagName).toBe("IMG"));
      expect(screen.getByRole("img", { name: "x.jpg" })).toHaveAttribute("data-tooltip", "x.jpg");
      expect(await screen.findByRole("img", { name: "y.jpg has no preview" })).toHaveAttribute(
        "data-tooltip",
        "y.jpg has no preview",
      );
    } finally {
      // Unmounted first: the drawn thumbnail gives its object URL back.
      cleanup();
      (global as any).URL.createObjectURL = createObjectURL;
      (global as any).URL.revokeObjectURL = revokeObjectURL;
    }
  });

  it("says how many files a files resource's collection holds, and draws none of them", async () => {
    apiFetch.mockResolvedValue(status({ fileCount: 4, samples: [] }));
    await renderPanel(
      item({ collection: { ...block, kind: "files", resource: "walk-records", counts: { file: 4 }, fileCount: 4 } }),
    );
    expect(screen.getByText("Kind").nextElementSibling).toHaveTextContent("Files");
    expect(screen.getByText("4 files")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Files in this collection" })).not.toBeInTheDocument();
    const drawn = (global as any).fetch.mock.calls.filter(([url]: [string]) => String(url).includes("/media/"));
    expect(drawn).toEqual([]);
  });

  it("names its resource and says what its fields, CRS and footprints cover", async () => {
    apiFetch.mockResolvedValue(status({ local: true, provider: "folder" }));
    await renderPanel(
      item({
        collection: {
          ...block,
          kind: "rasters",
          resource: "orthos",
          resourceName: "Drone orthoimagery",
          fields: ["year", "tile"],
          fieldValues: [
            { name: "year", type: "int", distinct: 2, values: ["2023", "2024"] },
            { name: "tile", type: "str", distinct: 400, min: "tile_0001", max: "tile_0400" },
          ],
          crs: ["EPSG:32616"],
          bounds: [-87.631543, 41.881246, -87.631156, 41.881392],
        },
      }),
    );
    expect(screen.getByText(/· Drone orthoimagery/)).toBeInTheDocument();
    expect(screen.getByText("year 2023, 2024 · tile tile_0001 to tile_0400")).toBeInTheDocument();
    expect(screen.getByText("EPSG:32616")).toBeInTheDocument();
    expect(screen.getByText("41.8812, -87.6315 to 41.8814, -87.6312")).toBeInTheDocument();
  });

  it("says how many picked files it was narrowed to, one in the singular", async () => {
    // Narrowed as the SideSeeing walk's datasets are: by picked files alone.
    const narrowedToPicked = async (files: number) => {
      cleanup();
      apiFetch.mockResolvedValue(status({ fileCount: files }));
      await renderPanel(
        item({
          collection: { ...block, counts: { image: files }, fileCount: files, narrowedBy: {}, chosenFiles: files },
        }),
      );
      return screen.getByText("Narrowed to").nextElementSibling?.textContent;
    };
    expect(await narrowedToPicked(1)).toBe("1 picked file");
    expect(await narrowedToPicked(2)).toBe("2 picked files");
  });

  it("stops following its Cache files job once the panel is closed", async () => {
    jest.useFakeTimers();
    try {
      // The poll in flight when the panel closes answers after it has.
      let answer: (job: unknown) => void = () => {};
      apiFetch.mockImplementation((path: string, opts?: RequestInit) => {
        if (path.endsWith("/cache") && opts?.method === "POST") {
          return Promise.resolve({ jobId: "j1", status: "queued", itemsDone: 0, itemsTotal: 2 });
        }
        if (path.startsWith("/api/discovery/jobs/")) {
          return new Promise((resolve) => {
            answer = resolve;
          });
        }
        return Promise.resolve(status());
      });
      let view: ReturnType<typeof render> | undefined;
      await act(async () => {
        view = render(
          <MemoryRouter>
            <DatasetDetailPanel dataset={item()} dataflowId={null} />
          </MemoryRouter>,
        );
      });
      await act(async () => {
        screen.getByRole("button", { name: "Cache files" }).click();
      });
      await act(async () => {
        jest.advanceTimersByTime(1000);
      });
      const polls = () => apiFetch.mock.calls.filter(([path]) => String(path).startsWith("/api/discovery/jobs/")).length;
      expect(polls()).toBe(1);
      view!.unmount();
      await act(async () => {
        answer({ jobId: "j1", status: "running", itemsDone: 1, itemsTotal: 2 });
      });
      await act(async () => {
        jest.advanceTimersByTime(10000);
      });
      expect(polls()).toBe(1);
    } finally {
      jest.useRealTimers();
    }
  });

  it("offers Cache files for a bucket's files and follows the job", async () => {
    apiFetch.mockImplementation((path: string, opts?: RequestInit) => {
      if (path.endsWith("/cache") && opts?.method === "POST") {
        return Promise.resolve({ jobId: "j1", status: "queued", itemsDone: 0, itemsTotal: 2 });
      }
      return Promise.resolve(status());
    });
    await renderPanel(item());
    expect(screen.getByText("0 of 2 files")).toBeInTheDocument();
    await act(async () => {
      screen.getByRole("button", { name: "Cache files" }).click();
    });
    expect(apiFetch).toHaveBeenCalledWith(
      "/api/discovery/collections/imported.xc1%401/cache",
      { method: "POST" },
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Caching…" })).toBeDisabled());
  });

  it("opened while its cache runs, as after a reload, shows that job and follows it", async () => {
    jest.useFakeTimers();
    try {
      const running = {
        jobId: "j1",
        status: "running",
        bytesRead: 0,
        totalBytes: null,
        stageMessage: "Caching files…",
        error: null,
        datasetId: null,
        dataset: null,
        alreadyPresent: false,
        unchanged: false,
        sourceId: "source.example.bucket@1",
        resourceId: "cache:imported.xc1@1",
        itemsDone: 1,
        itemsTotal: 2,
      };
      apiFetch.mockImplementation((path: string) => {
        if (path.startsWith("/api/discovery/jobs/")) return new Promise(() => {});
        return Promise.resolve(status({ cacheJob: running }));
      });
      await renderPanel(item());
      expect(screen.getByRole("button", { name: "Caching…" })).toBeDisabled();
      expect(screen.queryByRole("button", { name: "Cache files" })).toBeNull();
      expect(screen.getByText("1 of 2 files")).toBeInTheDocument();
      await act(async () => {
        jest.advanceTimersByTime(1000);
      });
      expect(apiFetch).toHaveBeenCalledWith("/api/discovery/jobs/j1");
    } finally {
      jest.useRealTimers();
    }
  });

  it("offers nothing to cache for a folder's files", async () => {
    apiFetch.mockResolvedValue(status({ local: true, provider: "folder", cachedFiles: 2 }));
    await renderPanel(item());
    expect(screen.queryByRole("button", { name: "Cache files" })).toBeNull();
    expect(screen.queryByText("On this machine")).toBeNull();
  });

  it("says a bucket this deployment mounts is read in place, and offers nothing to cache", async () => {
    apiFetch.mockResolvedValue(
      status({ local: true, readInPlace: true, bucketHost: "data.example.org", cachedFiles: 2, cachedBytes: 4096 }),
    );
    await renderPanel(item());
    expect(screen.getByText("Read in place from data.example.org")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cache files" })).toBeNull();
    expect(screen.queryByText("On this machine")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("names why a mounted bucket cannot be read now, and offers nothing to cache", async () => {
    apiFetch.mockResolvedValue(
      status({ readInPlace: false, bucketHost: "data.example.org", mountProblem: "the mount service is down" }),
    );
    await renderPanel(item());
    expect(screen.getByRole("alert")).toHaveTextContent(
      "data.example.org cannot be read now: the mount service is down",
    );
    expect(screen.queryByRole("button", { name: "Cache files" })).toBeNull();
    expect(screen.queryByText("On this machine")).toBeNull();
    expect(screen.queryByText(/Read in place from/)).toBeNull();
  });
});

describe("a photo of map tiles", () => {
  const PHOTO = "Cook County aerial photo 2025";
  const KEPT = "A node downloads the tiles it reads, and they stay here for its next runs.";
  const NOT_KEPT = "A node downloads the tiles it reads.";
  /** An index with footprints, by which a collection has a Footprints row. */
  const schema = { fields: [], crs: "EPSG:4326" };

  function photoStatus(over: Record<string, unknown> = {}) {
    return status({
      provider: "request",
      local: true,
      fileCount: 1,
      totalBytes: 0,
      cachedFiles: 1,
      samples: [{ fileId: "0d000082f0000be6", name: PHOTO, kind: "raster" }],
      ...over,
    });
  }

  /** The rows of the info section *name*, in their order, as they read. */
  function rowsOf(name: string): (string | null)[][] {
    const section = screen.getByText(name, { selector: "p" }).parentElement!;
    return Array.from(section.querySelectorAll("dl > div"), (row) => [
      row.querySelector("dt")!.textContent,
      row.querySelector("dd")!.textContent,
    ]);
  }

  /** The badges under the dataset's title. */
  function badges(): (string | null)[] {
    return Array.from(document.querySelector(".inspectorMeta")!.children, (one) => one.textContent).slice(0, 3);
  }

  it.each([
    ["with none here yet", { tilesHere: { count: 0, bytes: 0 } }, "0", KEPT],
    ["with 65 here", { tilesHere: { count: 65, bytes: 1153433 } }, "65 (1.1 MB)", KEPT],
    ["with more than a thousand here", { tilesHere: { count: 1024, bytes: 18153433 } }, "1,024 (17.3 MB)", KEPT],
    ["whose source has it no more", { tilesHere: null }, null, NOT_KEPT],
    ["before its status is read", null, null, NOT_KEPT],
  ])("says what its service answers with, %s", async (_when, answer, here, note) => {
    apiFetch.mockReturnValue(answer ? Promise.resolve(photoStatus(answer)) : new Promise(() => {}));
    await renderPanel(photoOfTiles({ schema }));

    expect(rowsOf("Endpoint")).toEqual([
      ["Answers with", "Map tiles"],
      ["From", `Cook County Aerial Imagery 2025 · ${PHOTO}`],
      ...(here ? [["Tiles downloaded", here]] : []),
      ["Zooms", "8 to 20, nodes read 19"],
      ["Tile size", "256 pixels"],
      ["CRS", "EPSG:3857"],
      ["Coverage", "41.4410, -88.2942 to 42.1782, -87.4912"],
      ["Added", "Dec 22, 2026"],
    ]);
    expect(screen.getByText(/^A node downloads/).textContent).toBe(note);
    expect(screen.getByRole("link", { name: "Cook County Aerial Imagery 2025" })).toHaveAttribute(
      "href",
      "/catalog/discovery/source.example.aerial-photos%401",
    );
    expect(screen.queryByText("Collection", { selector: "p" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cache files" })).toBeNull();
  });

  it("gives the address a map asks its service at, whole, after the Endpoint section, and copies it", async () => {
    const address = "https://maps.example.org/ImageServer/exportImage?bbox={bbox-epsg-3857}&size=256%2C256&f=image";
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    apiFetch.mockResolvedValue(photoStatus({ tilesHere: { count: 0, bytes: 0 }, mapAddress: address }));
    await renderPanel(photoOfTiles());

    const labels = Array.from(document.querySelectorAll(".infoSectionLabel"), (one) => one.textContent);
    expect(labels[labels.indexOf("Endpoint") + 1]).toBe("Address for maps");
    const section = within(screen.getByText("Address for maps").closest(".infoSection") as HTMLElement);
    expect(section.getByText(address, { selector: "code" })).toBeInTheDocument();
    expect(section.getByText("Maps stream it straight from its service.")).toBeInTheDocument();

    const copy = section.getByRole("button", { name: "Copy address for maps" });
    expect(copy).toHaveTextContent(/^Copy$/);
    await act(async () => {
      fireEvent.click(copy);
    });
    expect(writeText).toHaveBeenCalledWith(address);
    expect(copy).toHaveTextContent(/^Copied$/);
  });

  it.each([
    ["whose source has it no more", photoOfTiles, { tilesHere: null, mapAddress: null }],
    ["downloaded whole", photoDownloadedWhole, {}],
  ])("gives no address for maps of one %s", async (_which, photo, answer) => {
    apiFetch.mockResolvedValue(photoStatus(answer));
    await renderPanel(photo());
    expect(screen.queryByText("Address for maps")).toBeNull();
    expect(screen.queryByText(/^Maps stream it/)).toBeNull();
  });

  it("is an endpoint in its header, one of map tiles, and a collection in node code", async () => {
    apiFetch.mockResolvedValue(photoStatus({ tilesHere: null }));
    await renderPanel(photoOfTiles());
    expect(badges()).toEqual(["Imported", "Endpoint", "Map tiles"]);
    expect(screen.getByText("Endpoint", { selector: ".inspectorMeta span" })).toHaveClass("format_endpoint");
    expect(screen.getByText("Format").nextElementSibling).toHaveTextContent("Endpoint");
    expect(screen.getByText('curio_load_collection("imported.xtiles")')).toBeInTheDocument();
  });

  it("shows one tile as its picture, or the box of every picture that does not load", async () => {
    apiFetch.mockResolvedValue(photoStatus({ tilesHere: null }));
    await renderPanel(photoOfTiles());
    const strip = screen.getByRole("group", { name: "Map tiles" });
    expect(strip.children).toHaveLength(1);
    expect(await within(strip).findByRole("img", { name: `${PHOTO} has no preview` })).toHaveAttribute(
      "data-tooltip",
      `${PHOTO} has no preview`,
    );
  });

  it("downloaded whole, as one GeoTIFF, keeps a collection's rows, badges and strip", async () => {
    apiFetch.mockResolvedValue(photoStatus({ totalBytes: 4096, cachedBytes: 4096 }));
    await renderPanel(photoDownloadedWhole({ schema }));
    expect(rowsOf("Collection")).toEqual([
      ["Kind", "Rasters"],
      ["Indexed from", `Cook County Aerial Imagery 2025 · ${PHOTO}`],
      ["Files", "1 raster"],
      ["Total size", "4.0 KB"],
      ["Footprints", "EPSG:4326"],
      ["Raster CRS", "EPSG:32616"],
      ["Coverage", "41.4410, -88.2942 to 42.1782, -87.4912"],
      ["Positions", "No"],
      ["Indexed", expect.any(String)],
    ]);
    expect(badges()).toEqual(["Imported", "Collection", "Rasters"]);
    expect(screen.getByRole("group", { name: "Files in this collection" })).toBeInTheDocument();
    expect(screen.queryByText("Endpoint")).toBeNull();
    expect(screen.queryByText(/^A node downloads/)).toBeNull();
  });
});

describe("a table added from a storage source", () => {
  it("says it was combined, and from which source", async () => {
    await renderPanel(
      item({
        format: "parquet",
        collection: null,
        discoverySource: {
          sourceId: "source.curio.example-storage@1",
          sourceName: "Example storage",
          resourceId: "air-quality",
          fileCount: 9,
          fetchedAt: new Date().toISOString(),
        },
      }),
    );
    expect(screen.getByText("Added from")).toBeInTheDocument();
    expect(screen.getByText("9 files")).toBeInTheDocument();
    expect(screen.getByText("air-quality")).toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
  });
});
