/**
 * The links a page holds to the map tiles of the outputs its Autark maps draw
 * as images.
 *
 * A map whose basemap names an input (contracts/autkGrammar `autkMapTiles`)
 * draws it from tiles the Curio server makes of its stored output
 * (utils/mapTiledInputs). The page asks for a signed link to them (services/api
 * `mintMapTiles`), and asks again while the server prepares the image, which
 * takes up to five minutes the first time. A link opens the image to whoever
 * holds it, for eight hours, so it goes into the copy of the document the
 * grammar runs and nowhere else (adapters/node/autkMapTiles).
 *
 * The answer for an image that a tile service holds is that service's own
 * address (`fromService`), which the map asks for its tiles. It is public and
 * never lapses, so nothing renews it.
 *
 * One link is held for each output and part, and on a dashboard for the output
 * that named it when an Autark node handed it on, by the route it was asked on
 * (`mapTilesRoute`), in memory and for one sign-in. A run always asks, since
 * the server may have let an image's tiles go and makes them again when asked,
 * and a service's address may be another by then, but goes on with the address
 * it holds while that one opens the same image: the browser then draws the
 * tiles it kept.
 */
import { autkMapTiles } from '../../contracts/autkGrammar';
import dashboardRuns from '../../contracts/dashboardRuns.json';
import { mapTilesRoute, mintMapTiles, type MapTilesAnswer } from '../../services/api';
import { getToken } from '../../utils/authApi';
import type { GrammarInput } from '../../utils/grammarInput';
import { mapTiledOutputs, type StoredOutput } from '../../utils/mapTiledInputs';
import { pageDashboard } from '../../utils/requestHeaders';
import { describeError } from './autkRunSettlement';

/** A link to an output's map tiles: where a tile is, and what a map needs to place, limit and credit them. */
export type TilesLink = Omit<Extract<MapTilesAnswer, { state: 'ready' }>, 'expiresIn'> & {
    /** When the page asks for another, by its own clock: `Infinity`, never, for a service's address. */
    renewAt: number;
    /** When this one opens nothing more, by the same clock: never for a service's address. */
    lapsesAt: number;
};

/** Why there is no link. */
export type TilesRefused = Extract<MapTilesAnswer, { state: 'refused' }>;

/** How a link is asked for. */
export type TilesAsk = {
    /** A link not yet due for renewal is taken as it is: for a map drawn again after an edit, and for a renewal another map made. */
    held?: boolean;
    /** Ends the asking: a node stopped, run again or gone. */
    signal?: AbortSignal;
    /** Called before the server is asked, which can take minutes to answer with a link. */
    onWait?: () => void;
};

/** The waits before a link to an image the server prepares is asked for again: the last one from then on. */
const ASK_AGAIN_MS = [1_000, 2_000, 3_000, 5_000];
/** How long before a link lapses the page asks for another. */
const RENEW_BEFORE_MS = 5 * 60_000;
/** The refusal of an image whose files its reader may not see. */
const NOT_READABLE = 'collection-not-readable';

/** The links held, by route, output, part and the output that named it, and the sign-in they were asked with. */
const links = new Map<string, TilesLink>();
let askedAs: string | null = null;

/** The links held for the page's sign-in now: those of another are dropped. */
function heldLinks(): Map<string, TilesLink> {
    const signIn = getToken() ?? null;
    if (signIn !== askedAs) links.clear();
    askedAs = signIn;
    return links;
}

/** Ends after *ms*, or as *signal* aborts. */
export function pause(ms: number, signal?: AbortSignal): Promise<void> {
    return new Promise((resolve) => {
        if (signal?.aborted) {
            resolve();
            return;
        }
        const end = () => {
            clearTimeout(timer);
            signal?.removeEventListener('abort', end);
            resolve();
        };
        const timer = setTimeout(end, ms);
        signal?.addEventListener('abort', end);
    });
}

/** Whether what was refused may be given when asked again: no answer came, or the server was too busy or in trouble. */
export function mayPass({ status }: TilesRefused): boolean {
    return status === 0 || status === 429 || status >= 500;
}

/**
 * What *link* opens and for whom, as its token says it: all but its last two
 * parts, when it was signed and the signature. A service's address holds no
 * token, so all of it says which image it opens.
 */
function opens({ urlTemplate, fromService }: TilesLink): string {
    return fromService ? urlTemplate : urlTemplate.replace(/\.[\w-]+\.[\w-]+$/, '');
}

/**
 * A link to the map tiles of *output*, or why there is none; null once the
 * asking was stopped. While the server prepares the image it is asked again
 * after 1, 2 and 3 seconds, then every 5. A link held goes on when the server
 * fails in a way that may pass, until it lapses.
 */
export async function tilesLink(
    { fileName, part, namedBy: namer }: StoredOutput,
    { held = false, signal, onWait }: TilesAsk = {},
): Promise<TilesLink | TilesRefused | null> {
    // Only a dashboard asks which output named it: on a canvas one link serves the output, whatever named it.
    const namedBy = pageDashboard() ? namer : undefined;
    const key = JSON.stringify([mapTilesRoute(fileName), fileName, part, namedBy]);
    const holding = heldLinks().get(key);
    if (held && holding && Date.now() < holding.renewAt) return holding;
    onWait?.();
    for (let asked = 0; !signal?.aborted; asked += 1) {
        const askedAt = Date.now();
        const answer = await mintMapTiles(fileName, { part, namedBy, signal });
        if (signal?.aborted) break;
        if (answer.state === 'preparing') {
            await pause(ASK_AGAIN_MS[Math.min(asked, ASK_AGAIN_MS.length - 1)], signal);
            continue;
        }
        const kept = heldLinks().get(key);
        if (answer.state === 'refused') {
            if (kept && mayPass(answer) && Date.now() < kept.lapsesAt) return kept;
            heldLinks().delete(key);
            return answer;
        }
        // An answer that names no end has none.
        const { expiresIn = Infinity, ...given } = answer;
        const life = expiresIn * 1000;
        const link: TilesLink = {
            ...given,
            renewAt: askedAt + Math.max(life - RENEW_BEFORE_MS, life / 2),
            lapsesAt: askedAt + life,
        };
        if (kept && Date.now() < kept.renewAt && opens(kept) === opens(link)) {
            const { urlTemplate, renewAt, lapsesAt } = kept;
            Object.assign(link, { urlTemplate, renewAt, lapsesAt });
        }
        heldLinks().set(key, link);
        return link;
    }
    return null;
}

/** Why the image of the input *name* is not drawn, as the person reads it. */
export function tilesRefusal(name: string, { status, code, message }: TilesRefused): string {
    if (code === NOT_READABLE) {
        return `The imagery of ${name} comes from a dataset you cannot read in this dataflow. `
            + 'Once the owner adds that dataset to the dataflow, everyone who opens the dataflow or its dashboard sees it.';
    }
    const unsaid = status === 401
        ? 'you are signed out; sign in, then run this node again'
        : status === 0
            ? 'the server did not answer; try again in a moment'
            : `the server failed to open it (HTTP ${status}); try again in a moment`;
    return `${name} cannot be drawn: ${message ?? unsaid}.`;
}

/** What a run of a document has of the inputs its maps draw as map tiles, by the inputs' names. */
export type RunTiles = {
    /** The stored output of each. */
    outputs: Map<string, StoredOutput>;
    /** The link to the tiles of each. */
    links: Map<string, TilesLink>;
    /**
     * Why the maps go without the image of one: its reader may not see its
     * files, or a dashboard's dataflow no longer has it. The rest of the
     * document draws.
     */
    unread: Map<string, string>;
    /** Why the document is not drawn. */
    problem: string | null;
    /** The outputs that name one of them which a dashboard's dataflow no longer has. */
    gone: string[];
};

/** What a run has of them when its document draws no input as map tiles. */
export const NO_TILES: RunTiles = { outputs: new Map(), links: new Map(), unread: new Map(), problem: null, gone: [] };

/**
 * What a run of *spec* has of the inputs of *input* its maps draw as map
 * tiles, all asked for at once; null once it was stopped. *read* reads the
 * node's input (`mapTiledOutputs`): one that fails is why the document is not
 * drawn. The first one refused ends the asking for the others, unless the maps
 * go without it (`unread`).
 */
export async function tilesForRun(
    input: any,
    spec: any,
    { read, signal, ...ask }: TilesAsk & { read: (input: any) => Promise<GrammarInput> },
): Promise<RunTiles | null> {
    const { outputs, problem } = await mapTiledOutputs(input, spec, read).catch((error: unknown) => ({
        outputs: new Map<string, StoredOutput>(),
        problem: `${autkMapTiles(spec)[0].input} cannot be drawn: ${describeError(error).replace(/\.+$/, '')}.`,
    }));
    const tiles: RunTiles = { outputs, links: new Map(), unread: new Map(), problem, gone: [] };
    if (problem === null) {
        const asking = new AbortController();
        const stop = () => asking.abort();
        if (signal?.aborted) stop();
        signal?.addEventListener('abort', stop);
        await Promise.all([...outputs].map(async ([name, output]) => {
            const answer = await tilesLink(output, { ...ask, signal: asking.signal });
            if (answer?.state === 'ready') tiles.links.set(name, answer);
            else if (answer?.code === NOT_READABLE) tiles.unread.set(name, tilesRefusal(name, answer));
            else if (output.namedBy && answer?.code === dashboardRuns.rasterGone) {
                tiles.unread.set(name, tilesRefusal(name, answer));
                tiles.gone.push(output.namedBy);
            } else if (answer) {
                tiles.problem ??= tilesRefusal(name, answer);
                stop();
            }
        }));
        signal?.removeEventListener('abort', stop);
    }
    return signal?.aborted ? null : tiles;
}
