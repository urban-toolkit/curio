/**
 * The autk-map build the app bundles, for the tests of the map tiles its maps
 * draw (adapters/node/autkMapTiles): the check of a tile source, the order of a
 * map's layers, each layer's settings, the camera and `fitBounds` are
 * autk-map's own. jsdom has no WebGPU, so a layer makes no GPU pipeline, and a
 * map asks for no tile and draws no frame. A canvas has no size in jsdom, which
 * a map's `setView` asks of its own: `mapCanvas` gives it one.
 *
 *     jest.mock("@urban-toolkit/autk-map", () => require("<this file>").autkMapWithoutGpu(), { virtual: true });
 *
 * The build reads autk-core, which the suite stands in with its CommonJS build
 * (_support/autkComputeStandIns `autkCoreBuild`).
 */
import * as path from "path";

const BUILD = path.resolve(__dirname, "../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs");

/** autk-map, as CommonJS, whose maps start and draw without a GPU. */
export function autkMapWithoutGpu(): any {
    const build = jest.requireActual(BUILD);
    class AutkMap extends build.AutkMap {
        constructor(...args: unknown[]) {
            super(...args);
            const { layerManager, renderer } = this as any;
            const register = layerManager._register;
            layerManager._register = (layer: any) => {
                layer.createPipeline = () => undefined;
                return register.call(layerManager, layer);
            };
            renderer.configureContext = () => undefined;
        }

        async init(): Promise<void> {}

        draw(): void {}
    }
    return { ...build, AutkMap };
}

/** A canvas of *id* on the page, laid out at *width* by *height* CSS pixels. */
export function mapCanvas(id: string, width = 480, height = 300): HTMLCanvasElement {
    const canvas = document.createElement("canvas");
    canvas.id = id;
    for (const [name, value] of Object.entries({ clientWidth: width, clientHeight: height, offsetWidth: width, offsetHeight: height })) {
        Object.defineProperty(canvas, name, { value, configurable: true });
    }
    document.body.appendChild(canvas);
    return canvas;
}
