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
 * it comes back.
 */
import { grammarMaps } from './autkMapDrawing';
import { mapKey, type ViewPanes } from './autkViews';

/** A rectangle in the units of its map's workspace: west, south, east and north. */
type Box = readonly number[];

/** Where each lens of a node's maps started, and where it was left, by its map's key (autkViews `mapKey`). */
export type LensesLeft = ReadonlyMap<string | number, { start: Box; at: Box }>;

/** Set on a map: where its lens started. */
const LENS_START = Symbol.for('curio.autk.lensStart');

/** Where the lens of each map of *grammar* is, in their order: null for a map without one. */
const lensesOf = (grammar: unknown): Array<Box | null> => grammarMaps(grammar).map((map) => (map?.lens ? [...map.lens] : null));

/** Where the lenses of the maps *grammar* drew are left now, over *before*, whose places stand for the maps that show no lens. */
export function lensesLeft(grammar: unknown, panes: ViewPanes | null, before: LensesLeft): LensesLeft {
    const left = new Map(before);
    lensesOf(grammar).forEach((at, index) => {
        const start = grammarMaps(grammar)[index]?.[LENS_START] as Box | undefined;
        if (at && start) left.set(mapKey(panes, index), { start, at });
    });
    return left;
}

/**
 * Put each lens of the maps *grammar* just drew where it was *left*, unless it
 * starts elsewhere than it did then. The places they start at are all read
 * before one is moved: maps that share a lens move together.
 */
export function putLensesBack(grammar: unknown, panes: ViewPanes | null, left: LensesLeft): void {
    const maps = grammarMaps(grammar);
    const starts = lensesOf(grammar);
    starts.forEach((start, index) => { if (start) maps[index][LENS_START] = start; });
    starts.forEach((start, index) => {
        const was = left.get(mapKey(panes, index));
        if (start && was && start.every((edge, side) => edge === was.start[side])) maps[index].setLens([...was.at]);
    });
}

/**
 * The maps *drawn* of a document, each with a lens autk-grammar takes, out of
 * *all* its maps: one that shares the lens of a map left out, as a map with
 * nothing to draw is, would be refused. The first map of those that share it
 * has the lens in its place, one with an `id` before one without, by which the
 * others name it. With no id among them each starts a lens of its own there.
 */
export function lensesAtHand<View extends { entry: any }>(drawn: readonly View[], all: readonly any[]): View[] {
    return drawn.map((view) => {
        const name = view.entry?.lens;
        if (typeof name !== 'string' || drawn.some(({ entry }) => entry?.id === name)) return view;
        const sharing = drawn.filter(({ entry }) => entry?.lens === name);
        const first = sharing.find(({ entry }) => typeof entry.id === 'string') ?? sharing[0];
        const own = all.find((entry) => entry?.id === name)?.lens;
        return { ...view, entry: { ...view.entry, lens: view === first ? own : first.entry.id ?? own } };
    });
}
