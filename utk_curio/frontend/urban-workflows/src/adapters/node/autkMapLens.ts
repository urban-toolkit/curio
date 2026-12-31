/**
 * The lens of a map across the runs of its node.
 *
 * A document gives a map a `lens`: a rectangle people drag over the map, which
 * draws the layers with `isLens` inside it alone. autk-map draws and moves it,
 * and autk-grammar puts it where the document starts it and keeps one that
 * several maps share in one place. What is left to a node is that each of its
 * runs makes its maps anew, and leaves out a map with nothing to draw.
 *
 * So a node keeps where each lens was left (`lensesLeft`), and puts it there
 * again as its next run ends (`putLensesBack`), unless it starts elsewhere than
 * it did: a lens that starts at a region goes with the region once that moves.
 * While a document leaves its lens out (`isSkip`), its place is kept for when
 * it comes back. A lens that maps share is one, whichever of them a run draws.
 */
import { grammarMaps } from './autkMapDrawing';

/** A rectangle in the units of its map's workspace: west, south, east and north. */
type Box = readonly number[];

/** What a lens is known by from run to run: the `id` of the map it is of, else that map's place in the document. */
type LensKey = string | number;

/** Where each lens of a node's maps started, and where it was left. */
export type LensesLeft = ReadonlyMap<LensKey, { start: Box; at: Box }>;

/** Set on a map: which lens it shows, and where that one started. */
const LENS = Symbol.for('curio.autk.lens');

/** Which lens each of *views* shows, maps of a document with their places in it. */
export const lensKeys = (views: ReadonlyArray<{ index: number; entry: any }>): LensKey[] =>
    views.map(({ index, entry }) => (typeof entry?.lens === 'string' ? entry.lens : entry?.id ?? index));

/** Where the lenses of the maps *grammar* drew are left now, over *before*, whose places stand for the lenses it does not show. */
export function lensesLeft(grammar: unknown, before: LensesLeft): LensesLeft {
    const left = new Map(before);
    for (const map of grammarMaps(grammar)) {
        const shown = map?.[LENS] as { key: LensKey; start: Box } | undefined;
        if (shown && map.lens) left.set(shown.key, { start: shown.start, at: [...map.lens] });
    }
    return left;
}

/** How far each side of a lens may start from where it did, in parts of the lens, and it starts at the same place: less than a map shows. */
const SAME_PLACE = 1 / 1000;

function startsWhereItDid(start: Box, before: Box): boolean {
    const size = Math.max(before[2] - before[0], before[3] - before[1]);
    return start.every((edge, side) => Math.abs(edge - before[side]) <= size * SAME_PLACE);
}

/**
 * Put each lens of the maps *grammar* just drew, known by *keys* in their
 * order, where it was *left*, unless it starts elsewhere than it did then. The
 * places they start at are all read before one is moved: maps that share a
 * lens move together.
 */
export function putLensesBack(grammar: unknown, keys: readonly LensKey[], left: LensesLeft): void {
    const shown = grammarMaps(grammar).flatMap((map, index) => (map?.lens ? [{ map, key: keys[index], start: [...map.lens] as Box }] : []));
    for (const { map, key, start } of shown) map[LENS] = { key, start };
    for (const { map, key, start } of shown) {
        const was = left.get(key);
        if (was && startsWhereItDid(start, was.start)) map.setLens([...was.at]);
    }
}

/** The start of the `id` a map without one gets when others take its lens, which no document writes. */
const HOLDER = '__curio_lens_';

/**
 * The maps *drawn* of a document, each with a lens autk-grammar takes, out of
 * *all* its maps: one that shares the lens of a map left out, as a map with
 * nothing to draw is, would be refused. The first map of those that share it
 * has the lens in its place, one with an `id` before one without, and the
 * others take it from that one.
 */
export function lensesAtHand<View extends { entry: any }>(drawn: readonly View[], all: readonly any[]): View[] {
    return drawn.map((view) => {
        const name = view.entry?.lens;
        if (typeof name !== 'string' || drawn.some(({ entry }) => entry?.id === name)) return view;
        const sharing = drawn.filter(({ entry }) => entry?.lens === name);
        const holder = sharing.find(({ entry }) => typeof entry.id === 'string') ?? sharing[0];
        const id = holder.entry.id ?? `${HOLDER}${name}`;
        if (view !== holder) return { ...view, entry: { ...view.entry, lens: id } };
        const lens = all.find((entry) => entry?.id === name)?.lens;
        return { ...view, entry: { ...view.entry, ...(sharing.length > 1 ? { id } : {}), lens } };
    });
}
