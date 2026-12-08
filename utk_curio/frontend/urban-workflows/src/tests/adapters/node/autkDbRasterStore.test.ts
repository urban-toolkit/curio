/**
 * @jest-environment node
 */
/**
 * autk-db 5 keeps a raster's cells (a GeoTIFF's, a heatmap's) in a store of
 * each database, keyed by workspace and table, where autk-db 4 kept them in
 * one store the whole page shared. Each Autark node's run and each of its
 * loads goes on a database of its own, so two nodes that make a raster of the
 * same name at once each keep, draw and hand on their own, with no turn
 * between them (autkRasterTurn.test.ts, autkRasters.test.ts).
 *
 * The databases are autk-db's build as the app installs it, made and not
 * opened: a store is a database's own from the start. The build makes
 * DuckDB's worker from a class it reads as it loads, which Node lacks, so the
 * suite gives it one that is never made.
 */
import * as path from "path";

// Virtual, as the other suites mock Autark: autk-db's build reads autk-core.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

(globalThis as any).Worker = class {};
const { AutkDb } = require(path.resolve(__dirname, "../../../../node_modules/@urban-toolkit/autk-db/dist/autk-db.umd.cjs"));

describe("each autk-db database keeps its rasters in a store of its own", () => {
  test("two databases' rasters of one name are each their own", () => {
    const first = new AutkDb();
    const second = new AutkDb();
    const firstStore = (first as any).rasterStore;
    const secondStore = (second as any).rasterStore;
    expect(firstStore).toBeDefined();
    expect(firstStore).not.toBe(secondStore);

    firstStore.set("autk", "noise", { cells: "first" });
    secondStore.set("autk", "noise", { cells: "second" });
    expect(firstStore.get("autk", "noise")).toEqual({ cells: "first" });
    expect(secondStore.get("autk", "noise")).toEqual({ cells: "second" });

    // A database that drops its raster leaves the other's in place.
    firstStore.delete("autk", "noise");
    expect(firstStore.get("autk", "noise")).toBeUndefined();
    expect(secondStore.get("autk", "noise")).toEqual({ cells: "second" });
  });
});
