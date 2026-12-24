/**
 * autk-map colors a raster once, as it is drawn: with one color scale, built
 * once for the whole raster (urban-toolkit/autark#118, in autk-map 5.0.0), and
 * each of its distinct values once (urban-toolkit/autark#174, in the copy
 * Curio vendors).
 *
 * autk-map 4.1.1 built a d3 scale for every cell, through autk-core's
 * `ColorMap.getColor`, which kept the page busy for seconds while a map drew a
 * raster as large as SCOUT's flood grid. Both of autk-core's color builders
 * build their scale with `ColorMap.buildInterpolator`: once per cell through
 * `getColor` in 4.1.1, once per raster through `getColorFunction` in
 * autark#118. autk-map 5 requires autk-core's package, so the builder is
 * spied on where autk-map calls it. The first tests count the scales a raster
 * takes, and the values colored, on the build the app bundles; the others check
 * that every cell keeps the color `getColor` gives it.
 */
import * as path from "path";

const AUTARK = path.resolve(__dirname, "../../../../node_modules/@urban-toolkit");
// autk-map 5 requires autk-core's package, whose CommonJS entry loads its ES
// build: it gets autk-core's own CommonJS build, as the other tests of
// Autark's builds do.
jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkComputeStandIns").autkCoreBuild(), { virtual: true });
// The autk-map build the app bundles, as CommonJS. A raster layer is colored
// without WebGPU, which only drawing it asks for.
const { LayerManager } = require(path.join(AUTARK, "autk-map/dist/autk-map.umd.cjs"));
// autk-core as autk-map requires it, whose getColor gives the color of one cell.
const { ColorMap, ColorMapDomainStrategy, ColorMapInterpolator } = require("@urban-toolkit/autk-core");

afterEach(() => {
    jest.restoreAllMocks();
});

/** The colormap's domain; every value of the rasters below falls inside it. */
const DOMAIN: [number, number] = [-40, 40];

/** Raster sizes, width by height. */
const SIZES: [number, number][] = [[4, 3], [64, 48]];

/** A width by height ramp, row by row, whose first cell is nodata. */
function ramp(width: number, height: number): Float32Array {
    const values = new Float32Array(width * height);
    for (let i = 0; i < values.length; i++) {
        values[i] = ((i % width) - width / 2) * 0.5 + Math.floor(i / width) * 0.25;
    }
    values[0] = NaN;
    return values;
}

/** A raster layer of *values* in Reds over DOMAIN, made as autk-map makes one. */
function rasterLayer(width: number, height: number, values: Float32Array) {
    const config = {
        domainSpec: { type: ColorMapDomainStrategy.USER, params: DOMAIN },
        interpolator: ColorMapInterpolator.SEQ_REDS,
    };
    const layer = new LayerManager().addLayer(
        { id: "raster", zIndex: 0, typeLayer: "raster" },
        { opacity: 1, colormap: { config, computedDomain: DOMAIN } },
        {
            geometry: [{
                position: new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]),
                indices: new Uint32Array([0, 1, 2, 0, 2, 3]),
                texCoord: new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]),
            }],
            components: [{ nPoints: 4, nTriangles: 2, featureIndex: 0, featureId: 0 }],
            rasterResX: width,
            rasterResY: height,
            raster: values,
        },
    );
    return { layer };
}

describe("autk-map's raster colors", () => {
    test.each(SIZES)("a %i by %i raster is colored with one color scale, built once for the raster", (width, height) => {
        const values = ramp(width, height);
        const { layer } = rasterLayer(width, height, values);
        // From here on: the layer was made, and may have colored its raster then.
        const built = jest.spyOn(ColorMap, "buildInterpolator");
        layer.loadRaster(values);
        // The cells are colored as the map reads their colors to draw them.
        expect(layer.rasterData).toHaveLength(values.length * 4);
        expect({ cells: values.length, colorScalesBuilt: built.mock.calls.length })
            .toEqual({ cells: width * height, colorScalesBuilt: 1 });
    });

    test("a raster of few values, loaded in the default colors and again in its layer's, has each value colored once", () => {
        const values = Float32Array.from({ length: 64 * 48 }, (_, i) => (i % 97 === 0 ? NaN : (i % 5) * 10));
        const colored: number[] = [];
        const build = ColorMap.getColorFunction.bind(ColorMap);
        jest.spyOn(ColorMap, "getColorFunction").mockImplementation((...args: unknown[]) => {
            const colorOf = build(...args);
            return (value: number) => {
                colored.push(value);
                return colorOf(value);
            };
        });
        const { layer } = rasterLayer(64, 48, values);
        layer.loadRaster(values);
        expect(layer.rasterData).toHaveLength(values.length * 4);
        expect(colored.sort((a, b) => a - b)).toEqual([0, 10, 20, 30, 40]);
    });

    test.each(SIZES)("each cell of a %i by %i raster keeps the color getColor gives it", (width, height) => {
        const values = ramp(width, height);
        const { layer } = rasterLayer(width, height, values);
        const drawn: number[] = [];
        const expected: number[] = [];
        values.forEach((value, i) => {
            drawn.push(...Array.from(layer.rasterData.subarray(i * 4, i * 4 + 3) as Float32Array));
            if (Number.isNaN(value)) {
                expected.push(0, 0, 0);
                return;
            }
            const { r, g, b } = ColorMap.getColor(value, ColorMapInterpolator.SEQ_REDS, DOMAIN);
            expected.push(r, g, b);
        });
        expect(drawn).toEqual(expected);
    });
});
