/**
 * The page's WebGPU device, which autk-map's maps share: the first map that
 * asks for it asks the browser (`Renderer.initWebGPU`), and every other map
 * of the page waits for that ask and gets the same device.
 */
import { RunCancelled } from './autkDbClose';

/**
 * Wait until the page has its WebGPU device, or the browser refused it, as a
 * map's run does before it asks for its database's place (autkDbClose
 * `MOST_AUTK_DBS`): a run that waits for the device holds no place another
 * run could load in. Settles once the device is given or refused; a map's
 * own start then fails on a refused device as it does without this wait.
 * Fails only with `RunCancelled`, when *signal*, its run's, aborts first.
 */
export async function awaitMapDevice(signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) throw new RunCancelled();
    const { Renderer, MapStyle } = await import('@urban-toolkit/autk-map').catch(() => ({} as Record<string, undefined>));
    if (typeof Renderer !== 'function' || typeof MapStyle !== 'function') return;
    let asked: Promise<unknown>;
    try {
        // autk-map keeps the device's ask on its Renderer, which each map's
        // renderer awaits: a renderer of no map asks as one of them does.
        asked = Promise.resolve(new Renderer(document.createElement('canvas'), new MapStyle()).initWebGPU());
    } catch {
        return;
    }
    await new Promise<void>((resolve, reject) => {
        const gone = () => reject(new RunCancelled());
        if (signal?.aborted) {
            gone();
            return;
        }
        signal?.addEventListener('abort', gone, { once: true });
        const settled = () => {
            signal?.removeEventListener('abort', gone);
            resolve();
        };
        asked.then(settled, settled);
    });
}
