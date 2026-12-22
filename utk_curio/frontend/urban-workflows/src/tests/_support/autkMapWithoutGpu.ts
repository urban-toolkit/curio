/**
 * The autk-map build the app bundles, for the tests of the map tiles its maps
 * draw (adapters/node/autkMapTiles): the check of a tile source, the order of a
 * map's layers, each layer's settings, the camera and `fitBounds` are
 * autk-map's own. jsdom has no WebGPU, so a layer makes no GPU pipeline, and a
 * map asks for no tile and draws no frame. A canvas has no size in jsdom, which
 * a map's `setView` asks of its own: `layOutCanvases` gives every one a size.
 *
 *     jest.mock("@urban-toolkit/autk-map", () => require("<this file>").autkMapWithoutGpu(), { virtual: true });
 *
 * The build reads autk-core, which the suite stands in with its CommonJS build
 * (_support/autkComputeStandIns `autkCoreBuild`).
 */
import * as path from "path";

const BUILD = path.resolve(__dirname, "../../../node_modules/@urban-toolkit/autk-map/dist/autk-map.umd.cjs");

/** Every map made, in order, for a suite whose node makes its own. */
export const mapsMade: any[] = [];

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
            mapsMade.push(this);
        }

        async init(): Promise<void> {}

        draw(): void {}
    }
    // What a node asks for the page's device through (adapters/node/autkMapDevice).
    class Renderer extends build.Renderer {
        async initWebGPU(): Promise<void> {}
    }
    return { ...build, AutkMap, Renderer };
}

/** The layers of *map*, the bottom one first: each one's title, and whether it is hidden. */
export const layersOf = (map: any): string[] =>
    map.layerManager.layers.map((layer: any) => `${layer.layerInfo.id}${layer.layerRenderInfo.isSkip ? " (hidden)" : ""}`);

/** Lay every canvas out at 480 by 300 CSS pixels, one a node makes too. */
export function layOutCanvases(): void {
    for (const [name, value] of Object.entries({ clientWidth: 480, clientHeight: 300, offsetWidth: 480, offsetHeight: 300 })) {
        Object.defineProperty(HTMLCanvasElement.prototype, name, { value, configurable: true });
    }
}

/** A canvas of *id* on the page, laid out. */
export function mapCanvas(id: string): HTMLCanvasElement {
    layOutCanvases();
    const canvas = document.createElement("canvas");
    canvas.id = id;
    document.body.appendChild(canvas);
    return canvas;
}
