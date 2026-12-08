/**
 * @jest-environment node
 */
/**
 * autk-db 5's getLayer answers a raster table, one with no geometry, with the
 * database's own getRaster, at the raster's own extent, where autk-db 4 gave
 * a raster the workspace's extent once a layer with geometry had set one.
 * Curio names the bands of a raster it loaded on that getRaster
 * (autkRasters `withRasterSources`), so the grammar's reads by either get
 * them, and a map that starts with the raster is placed by its own extent.
 *
 * The database is autk-db's build as the app installs it, made and not
 * opened: it holds what its init() would make for a read to go on, its tables
 * are what each case says, and its getRaster is a function of the database
 * itself, as Curio's is. The build makes DuckDB's worker from a class it reads
 * as it loads, which Node lacks, so the suite gives it one that is never made.
 */
import * as path from "path";

// Virtual, as the other suites mock Autark: autk-db's build reads autk-core.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });

(globalThis as any).Worker = class {};
const { AutkDb } = require(path.resolve(__dirname, "../../../../node_modules/@urban-toolkit/autk-db/dist/autk-db.umd.cjs"));

/** What getRaster gives: the raster's own extent and one feature with no geometry. */
const RASTER = {
  type: "FeatureCollection",
  bbox: [10, 20, 30, 50],
  features: [{ type: "Feature", geometry: null, properties: { rasterResX: 2, rasterResY: 2, bands: [{ id: "band_1", label: "noise" }] } }],
};

/** A database made and not opened, whose tables are *tables*, read as if it were open. */
function readableDb(tables: any[]): any {
  const db = new AutkDb();
  Object.assign(db, { db: {}, conn: {}, getLayerUseCase: { exec: jest.fn(async () => ({ type: "FeatureCollection", features: [] })) } });
  db.getTablesMetadata = () => tables;
  return db;
}

describe("autk-db's getLayer of a raster table", () => {
  test("is the database's own getRaster, as Curio wraps it, at the raster's own extent", async () => {
    const db = readableDb([{ name: "input_0", source: "geotiff", type: "raster", columns: [{ name: "width", type: "INTEGER" }] }]);
    db.getRaster = jest.fn(async () => RASTER);

    expect(await db.getLayer("input_0")).toBe(RASTER);
    expect(db.getRaster).toHaveBeenCalledWith("input_0");
    expect(db.getLayerUseCase.exec).not.toHaveBeenCalled();
  });

  test("guard: a table with geometry is read as a layer, not by getRaster", async () => {
    const db = readableDb([{ name: "roads", source: "geojson", type: "roads", columns: [{ name: "geometry", type: "GEOMETRY" }] }]);
    db.getRaster = jest.fn(async () => RASTER);

    // The layer read goes on to the workspace's extent, which a database
    // that was never opened may not have: only what it read is asked here.
    await db.getLayer("roads").catch(() => undefined);
    expect(db.getLayerUseCase.exec).toHaveBeenCalled();
    expect(db.getRaster).not.toHaveBeenCalled();
  });
});
