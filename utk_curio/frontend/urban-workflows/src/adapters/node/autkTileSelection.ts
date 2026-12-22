/**
 * The map tiles people select on an Autark node's maps, by their basemaps
 * (`isPick`, contracts/autkGrammar `autkTilePicks`): the select a pick is told
 * as, the tiles a draw puts back from the selection tags on the node, and
 * those each map lights.
 *
 * A tile is a row of no table. A pick holds the ids of its tiles, and a tag on
 * `tile_id`, a linked view and an agent's selection name tiles by their ids
 * too, of any zoom (utils/references/tileSelections); a map lights the tiles
 * of its own zoom that they stand for.
 */
import { NodeType, VisInteractionType } from '../../constants';
import { autkTilePicks } from '../../contracts/autkGrammar';
import type { TagRead } from '../../providers/flow/flowContextTypes';
import { newestAutkSelect, selectsOfView, type AutkSelect } from '../../utils/autkSelects';
import { AGENT_CHANGE, agentChangeOfSelect, type AgentSelectionEntry } from '../../utils/references/agentSelections';
import { DRAWN_AGAIN, type SelectionTag } from '../../utils/references/selectionTags';
import {
    TILE_ID, isTileSelect, tileIdsPicked, tileSelect, tileSelectState, tilesAt,
} from '../../utils/references/tileSelections';
import { isActiveSelect, type IncomingSelection } from '../../utils/selectionMatch';
import { grammarMaps } from './autkMapDrawing';
import { tileLayerOf } from './autkMapState';
import { mapEntries, type ViewPanes } from './autkViews';

/** A map whose basemap's tiles can be selected, as the node drew it. */
export type TileMap = {
    /** Its place among the document's maps. */
    index: number;
    /** Its `id`, which a tag on one view names; null without one. */
    id: string | null;
    /** Its basemap's title, the id of the layer that draws the tiles. */
    title: string;
    /** The zoom of the tiles a pick takes (autk-map's `pickZoom`), which their numbers are of. */
    zoom: number;
    /** Whether the document has people select tiles on it. */
    selects: boolean;
    /** Whether a click on it selects tiles now: its menu, or a Map Editor node, can give Click to another layer. */
    hasClick: boolean;
    /** The tiles its document picks (the basemap's `pickedComps`), by their numbers. */
    picked: number[];
};

/**
 * The maps of *grammar*, which drew *spec* in *panes*, whose basemaps' tiles
 * can be selected. autk-map selects none on a map with terrain.
 */
export function tileMapsOf(grammar: unknown, spec: any, panes: ViewPanes | null): TileMap[] {
    const entries = mapEntries(spec);
    const selecting = autkTilePicks(spec).map(({ index }) => index);
    return grammarMaps(grammar).flatMap((map, index): TileMap[] => {
        const layer = tileLayerOf(map);
        if (!layer || layer.supportsPicking === false) return [];
        const id = (panes ?? []).find((pane) => pane.kind === 'map' && pane.index === index)?.id;
        const picked = entries[index]?.basemap?.pickedComps;
        return [{
            index,
            id: typeof id === 'string' && id !== '' ? id : null,
            title: layer.layerInfo.id,
            zoom: layer.pickZoom,
            selects: selecting.includes(index),
            hasClick: layer.layerRenderInfo?.isClick === true,
            picked: Array.isArray(picked) ? picked.filter(Number.isInteger) : [],
        }];
    });
}

/** The select a map's view tells of the tiles *numbers* of *zoom* selected on it. */
export function tilesTold(numbers: readonly number[], zoom: number): AutkSelect {
    return { ...tileSelect(numbers, zoom), priority: 1, source: NodeType.AUTK_GRAMMAR };
}

/** The select a view tells once it holds nothing of *select*: on the same table, or of tiles of the same zoom. */
export function emptiedSelect(select: AutkSelect | undefined): AutkSelect {
    return {
        type: VisInteractionType.UNDETERMINED,
        data: [],
        priority: 1,
        source: NodeType.AUTK_GRAMMAR,
        ...(isTileSelect(select) ? { tileZoom: select.tileZoom } : { layerRef: select?.layerRef }),
    };
}

/** What an agent's selection is on a map: its tiles, by their numbers, none when they are more than a map selects; how many they are all the same; and its change. */
export type AgentTiles = { numbers: number[]; count: number; change: string };

/**
 * What the agent's selection *entry* stands for on *map*: null when the entry
 * is on a layer's rows, and when the document has nobody select tiles there.
 */
export function agentTilesOn(map: TileMap | undefined, entry: AgentSelectionEntry): AgentTiles | null {
    if (!map?.selects || entry.field !== TILE_ID || entry.layer !== undefined) return null;
    const { numbers, count } = tilesAt(entry.values, map.zoom);
    return { numbers: numbers ?? [], count, change: entry.changeId };
}

/** The tiles of *map* that its select *select* holds, by their numbers: none for rows, and null when it holds only how many there are. */
function numbersHeld(select: AutkSelect | undefined, map: TileMap): number[] | null {
    if (!isTileSelect(select)) return [];
    const state = tileSelectState(select);
    return 'ids' in state ? tilesAt(state.ids, map.zoom).numbers ?? [] : null;
}

const sameNumbers = (a: readonly number[] | null | undefined, b: readonly number[]): boolean =>
    !!a && a.length === b.length && a.every((number, at) => number === b[at]);

const holdsIds = (tag: SelectionTag): boolean => (tag.ids?.length ?? 0) > 0;

/** The tags among *tags* on the tiles of *map* alone: those that name it, or, in a node of one view (*ofOneView*), every one on tiles. */
const tagsOfMap = (tags: readonly SelectionTag[], map: TileMap, ofOneView: boolean): SelectionTag[] =>
    tags.filter((tag) => tag.column === TILE_ID && (ofOneView || (tag.view !== undefined && tag.view === map.id)));

/** The tiles of *map* that *tags* hold together, by their numbers. */
const numbersIn = (tags: readonly SelectionTag[], map: TileMap): number[] =>
    tilesAt(tags.flatMap((tag) => tag.ids ?? []), map.zoom).numbers ?? [];

/**
 * Whether the tags on *map* hold other tiles than the agent's selection
 * *agents*, which a draw can put back: what a person selected there instead,
 * and what the next run reads. Tags that hold no tile, as one just added does,
 * say nothing of the kind.
 */
export function tagsHoldOthers(tags: readonly SelectionTag[], map: TileMap, agents: AgentTiles, ofOneView: boolean): boolean {
    const numbers = numbersIn(tagsOfMap(tags, map, ofOneView), map);
    return map.hasClick && numbers.length > 0 && !sameNumbers(agents.numbers, numbers);
}

/** The tiles a draw shows again on a map: a person's, or, by its change, those of an agent's selection the map shows. */
export type TilesBack = { map: TileMap; numbers: number[]; change: string | null };

/** The tiles a draw puts back: each map's, the newest last, and whether the node's newest selection is then an empty one all the same. */
export type PutBack = { back: TilesBack[]; newestIsEmpty: boolean };

/**
 * The tiles that *tags*, the tags on a node, hold, back on *maps*, those a
 * draw of the node made.
 *
 * A tag that names a view comes back on that view, with every other tag on it.
 * A tag on the whole of a node of several views holds its newest selection,
 * whichever view made it. It comes back on the map whose agent's selection,
 * else whose own tag, holds the same tiles, else on one that no tag names: the
 * map that held them before the draw, else the first that shows no agent's.
 * Never on a map with another tag of its own: the two would be one selection,
 * and both be written anew. When it is empty, or comes back on none, the
 * node's newest selection after the draw is an empty one, so it takes no
 * other map's tiles.
 *
 * Nothing comes back where a click selects no tiles, as nobody could drop them
 * there, but for an agent's, which is taken off as it was put in.
 *
 * *agentTiles*: what the agent's selection a map shows stands for on it. Tags
 * that hold just that were written by it, and are no selection of a person's.
 * *before*: each map's select before the draw, by its place, the oldest first.
 */
export function tilesPutBack(
    tags: readonly SelectionTag[],
    maps: readonly TileMap[],
    { ofOneView, agentTiles, before }: {
        ofOneView: boolean;
        agentTiles: (map: TileMap) => AgentTiles | null;
        before: ReadonlyMap<number, AutkSelect>;
    },
): PutBack {
    const back = new Map<TileMap, TilesBack>();
    const putBack = (map: TileMap, held: readonly SelectionTag[]) => {
        const numbers = numbersIn(held, map);
        const agents = agentTiles(map);
        const change = agents && sameNumbers(agents.numbers, numbers) ? agents.change : null;
        if (numbers.length > 0 && (map.hasClick || change !== null)) back.set(map, { map, numbers, change });
    };
    for (const map of maps) putBack(map, tagsOfMap(tags, map, ofOneView));

    const whole = ofOneView ? [] : tags.filter((tag) => tag.column === TILE_ID && tag.view === undefined);
    const held = whole.filter(holdsIds);
    let newest: TileMap | undefined;
    if (held.length > 0) {
        const free = maps.filter((map) => map.hasClick && tagsOfMap(tags, map, false).length === 0);
        newest = maps.find((map) => sameNumbers(agentTiles(map)?.numbers, numbersIn(held, map)))
            ?? maps.find((map) => sameNumbers(back.get(map)?.numbers, numbersIn(held, map)))
            ?? free.find((map) => sameNumbers(numbersHeld(before.get(map.index), map), numbersIn(held, map)))
            ?? free.find((map) => agentTiles(map) === null)
            ?? free[0];
        if (newest && !back.has(newest)) putBack(newest, held);
    }
    const order = [...before.keys()];
    const age = (map: TileMap) => (map === newest ? Infinity : order.indexOf(map.index));
    return {
        back: [...back.values()].sort(({ map: a }, { map: b }) => (age(a) === age(b) ? b.index - a.index : age(a) - age(b))),
        newestIsEmpty: whole.length > 0 && !(newest && back.has(newest)),
    };
}

/** The selects of a node's views, by the keys it tells them under (utils/autkSelects). */
export type SelectsByKey = Record<string, AutkSelect>;

/**
 * What a draw makes of the selects *last* that its node's views held, given
 * the tiles it puts back: *told*, one report of them all, marked as the
 * draw's; *held*, the selects of a person's tiles, which the views hold from
 * then on; and *emptied*, those told in place of the others that held a
 * selection.
 *
 * The newest select is at priority 1, the tiles put back last, unless the
 * node's newest selection stays an empty one. An agent's selection is told
 * marked as the agent's, whether it is put back or not. *keys* are the keys of
 * the node's views, and *keyOf* gives a map's.
 */
export function selectsAfterDraw(
    last: ReadonlyMap<string, AutkSelect>,
    { back, newestIsEmpty }: PutBack,
    keys: readonly string[],
    keyOf: (map: TileMap) => string,
): { told: SelectsByKey; held: Map<string, AutkSelect>; emptied: Array<[string, AutkSelect]> } {
    const shown = back.map(({ map, numbers, change }): [string, AutkSelect] =>
        [keyOf(map), { ...tilesTold(numbers, map.zoom), ...(change === null ? {} : { [AGENT_CHANGE]: change }) }]);
    const isBack = new Set(shown.map(([key]) => key));
    const emptied = [...last].filter(([key, select]) => !isBack.has(key) && isActiveSelect(select))
        .map(([key, select]): [string, AutkSelect] =>
            [key, { ...emptiedSelect(select), ...(agentChangeOfSelect(select) === null ? {} : { [AGENT_CHANGE]: null }) }]);
    const other = keys.find((key) => !isBack.has(key));
    if (newestIsEmpty && shown.length > 0 && emptied.length === 0 && other !== undefined) {
        emptied.push([other, emptiedSelect(undefined)]);
    }
    const all = newestIsEmpty ? [...shown, ...emptied] : [...emptied, ...shown];
    const asDrawn = (select: AutkSelect, at: number): AutkSelect =>
        ({ ...select, priority: shown.length === 0 || at === all.length - 1 ? 1 : 0, [DRAWN_AGAIN]: true });
    return {
        told: Object.fromEntries(all.map(([key, select], at) => [key, asDrawn(select, at)])),
        held: new Map(shown.filter((_, at) => back[at].change === null)),
        emptied: emptied.map(([key, select]) => [key, { ...select, [DRAWN_AGAIN]: true }]),
    };
}

/** What the tags among *tags* that hold tiles read their node by: those that a run that drew nothing leaves as they are. */
export function tileReadsHeld(tags: readonly SelectionTag[]): TagRead[] {
    return tags.filter((tag) => tag.column === TILE_ID && holdsIds(tag)).map(({ view, column }) => ({ view, column }));
}

/**
 * What the tags among *tags* that hold tiles read their node by, where the
 * selection *told* gives them tiles: those that a draw that tells it keeps.
 */
export function tileReadsKept(tags: readonly SelectionTag[], told: SelectsByKey): TagRead[] {
    return tileReadsHeld(tags).filter(({ view }) => {
        const newest = newestAutkSelect(view === undefined ? told : selectsOfView(told, view));
        return isTileSelect(newest) && isActiveSelect(newest);
    });
}

/**
 * The tiles *map* lights, by their numbers: those of the agent's selection it
 * shows (*agents*), else those that the selections it receives name
 * (*received*), else those of its own select (*own*), a pick or what a draw
 * put back, else, until a person selects on it, those its document picks. Only
 * where a click selects tiles, as a map lights rows on the layer that picks,
 * but for the agent's. Null when its own select holds only how many tiles it
 * picks: autk-map lit them as they were picked, and Curio cannot name them.
 */
export function tilesLit(
    map: TileMap,
    { agents, received, own }: { agents: AgentTiles | null; received: readonly IncomingSelection[]; own: AutkSelect | undefined },
): number[] | null {
    if (agents) return agents.numbers;
    if (!map.hasClick) return [];
    const named = tilesAt(tileIdsPicked(received), map.zoom).numbers ?? [];
    if (named.length > 0) return named;
    // An agent's selection taken off a view leaves an empty select that no person made.
    const untouched = own === undefined || (AGENT_CHANGE in own && !isActiveSelect(own));
    return untouched ? map.picked : numbersHeld(own, map);
}

/** West, south, east and north, in degrees, of the tiles *numbers* of *zoom* together. */
export function tilesBounds(numbers: readonly number[], zoom: number): [number, number, number, number] {
    const columns = 2 ** zoom;
    let west = Infinity, north = Infinity, east = -Infinity, south = -Infinity;
    for (const number of numbers) {
        const column = number % columns, row = Math.floor(number / columns);
        west = Math.min(west, column);
        east = Math.max(east, column + 1);
        north = Math.min(north, row);
        south = Math.max(south, row + 1);
    }
    const longitude = (column: number) => (column / columns) * 360 - 180;
    const latitude = (row: number) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * row) / columns))) * 180) / Math.PI;
    return [longitude(west), latitude(south), longitude(east), latitude(north)];
}
