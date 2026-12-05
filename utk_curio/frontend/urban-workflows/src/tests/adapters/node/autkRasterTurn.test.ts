/**
 * Two Autark nodes on one page can make a raster of the same name at once:
 * two documents can each make a heatmap `noise`, in their run after its
 * passes (`after: 'compute'`) or in their data section's load. autk-db 5 keeps
 * a raster's cells in a store of each database, keyed by workspace and table
 * (autkDbRasterStore.test.ts), and each node's run and each load goes on a
 * database of its own, so each node hands on and draws its own raster, and
 * neither waits for the other: a node takes no turn on the page.
 *
 * The databases are stand-ins that keep their rasters as autk-db 5 keeps
 * them, a store each, keyed by workspace and table; a test holds one of them
 * once it stored its raster, to interleave two nodes.
 */
const mockFetchRaster = jest.fn();
jest.mock("../../../services/api", () => ({
  fetchRaster: (...args: any[]) => mockFetchRaster(...args),
  fetchData: jest.fn(),
}));

import { readBackAfterCompute } from "../../../adapters/node/autkHandOn";
import { grammarRaster } from "../../../adapters/node/autkLayerMaterialize";

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

/** A gate a test opens: `shut` settles once `open` is called. */
function gate(): { shut: Promise<void>; open: () => void } {
  let open: () => void = () => undefined;
  const shut = new Promise<void>((resolve) => {
    open = resolve;
  });
  return { shut, open };
}

/**
 * A node's database, whose rasters are kept in a store of its own: each
 * raster it makes holds *cells*, and is held after it is stored until *held*
 * settles.
 */
function nodeDb(cells: string, held: Promise<void> = Promise.resolve()) {
  const store = new Map<string, string>();
  return {
    /** Make the raster *table* in the default workspace, as autk-db's buildHeatmap does. */
    make: async (table: string) => {
      await tick();
      store.set(`autk.${table}`, cells);
      await held;
    },
    // getRaster queries its table first, then reads the store.
    getRaster: jest.fn(async (table: string) => {
      await tick();
      return {
        type: "FeatureCollection",
        bbox: [0, 0, 2, 1],
        features: [{ type: "Feature", geometry: null, properties: { cells: store.get(`autk.${table}`), rasterResX: 2, rasterResY: 1, bands: [] } }],
      };
    }),
    getWorkspaceConfiguration: () => ({ crs: "EPSG:3395" }),
  };
}

/** A heatmap a document makes; after its passes when *after* is set. */
const heatmap = (after?: "compute") => ({
  type: "heatmap", outputTableName: "noise", joinDataRef: "copied", near: { distance: 600 },
  grid: { rows: 1, columns: 2 }, ...(after ? { after } : {}),
});

/** autk-grammar's data adapter, as a stand-in that makes a heatmap in the database it is handed. */
const makingAdapter = () => ({ resolveSource: jest.fn(async (db: any, source: any) => db.make(source.outputTableName)) });

/** What autk-grammar's enterWorkspace does to a database here: nothing, for the default workspace. */
const enterWorkspace = async () => undefined;

const cellsOf = (collection: any) => collection.features[0].properties.cells;

describe("two nodes that make a raster of one name at once", () => {
  test("two nodes' runs that make a raster of one name after their passes, interleaved, each hand on their own", async () => {
    const firstMade = gate();
    const first = nodeDb("first", firstMade.shut);
    const second = nodeDb("second");
    const after = [heatmap("compute")];

    // The first run makes its raster and is held there; the second run makes
    // its own, and its node reads it back as the run ends.
    const firstRun = first.make("noise");
    await second.make("noise");
    const secondRead = await readBackAfterCompute(second, enterWorkspace, after, {});
    firstMade.open();
    await firstRun;
    const firstRead = await readBackAfterCompute(first, enterWorkspace, after, {});

    expect(cellsOf(firstRead.get("noise")!.geojson)).toBe("first");
    expect(cellsOf(secondRead.get("noise")!.geojson)).toBe("second");
  });

  test("two nodes' loads that make a raster of one name at once each read their own, and neither waits for the other", async () => {
    const firstMade = gate();
    const first = nodeDb("first", firstMade.shut);
    const second = nodeDb("second");
    const adapter = makingAdapter();

    const loadingFirst = grammarRaster(first, heatmap(), adapter);
    // The second load makes and reads its raster while the first's is held.
    const secondRaster = await grammarRaster(second, heatmap(), adapter);
    firstMade.open();
    const firstRaster = await loadingFirst;

    expect(cellsOf(firstRaster.geojson)).toBe("first");
    expect(cellsOf(secondRaster.geojson)).toBe("second");
    // Each with the grid its cells lie on.
    expect(firstRaster.geojson.grid).toMatchObject({ crs: "EPSG:3395", width: 2, height: 1 });
  });
});
