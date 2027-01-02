/**
 * An Autark node's views, as its run reads them: a list of maps and a list of
 * plots, each in a pane of its own and known by the key autk-grammar knows it
 * by.
 *
 * A document's `map` and `plot` are each one object or a list; either way the
 * run reads a list (`mapEntries`, `plotEntries`), in the document's order,
 * which is the order autk-grammar draws them in (its `maps`). The grammar's
 * `arrangeViews` gives each view its pane, in that order, maps first, and the
 * key the grammar knows it by (`ViewPane.key`): a map's `id`, else its index,
 * autk-grammar's `MapId`, which its `map:picking` events name a map by and its
 * calls that address one map (`highlightOnMap`, `mapLayer`, ...) take, a
 * string by `id` and a number by index; a plot's `id`, else its `dataRef`,
 * which its `plot:selection` events name it by and its plot calls take. The
 * run reads every key from the panes of the document it ran (`mapKey`,
 * `plotKey`).
 *
 * Every per-view step of a run reads them here: each view's pane and element
 * (`layOutPanes`, `viewTargets`), the selections each view receives
 * (`receivedByView`) and what each lights, on its own map or plot alone
 * (`lightViews`), a pick read from the map that picked
 * (`autkMapState.pickOn`), a brush from the plot that brushed (`plotEntryOf`)
 * and the views a redraw keeps (`autkMapView.keepMapViews`).
 */
import type { ViewArrangement, ViewPane } from '@urban-toolkit/autk-grammar';
import { autkViewProblem, listOf } from '../../contracts/autkGrammar';
import { autkTableKey, autkWorkspaceOf } from './autkDataCompile';
import { grammarMaps } from './autkMapDrawing';

/** A document's views as autk-grammar's `arrangeViews` places them: one pane per view, maps first. */
export type ViewPanes = readonly ViewPane[];

/**
 * The links of *spec* that name views and layers it draws: those the grammar
 * wires. A run that leaves out a plot or a layer whose table it does not have
 * leaves out the links to it too, which autk-grammar would refuse.
 */
export function linksAtHand(spec: any): any[] {
    const links: any[] = Array.isArray(spec?.links) ? spec.links : [];
    return links.filter((link) => autkViewProblem({ map: spec?.map, plot: spec?.plot, links: [link] }) === null);
}

/**
 * The workspace of the views of *spec* that draw the table *layer*: the first
 * map whose layers name it, else the first plot of it, else the first view.
 */
export function workspaceOfLayer(spec: any, layer: string | undefined): string | undefined {
    const map = mapEntries(spec).find((entry) =>
        (Array.isArray(entry?.layerRefs) ? entry.layerRefs : []).some((ref: any) => ref?.dataRef === layer));
    if (map) return autkWorkspaceOf(map);
    const plot = plotEntries(spec).find((entry) => entry?.dataRef === layer);
    return autkWorkspaceOf(plot ?? mapEntries(spec)[0] ?? plotEntries(spec)[0]);
}

/** The maps *spec* draws, in its order: a `map` written as one object is the one entry. */
export function mapEntries(spec: any): any[] {
    return listOf<any>(spec?.map);
}

/** The plots *spec* draws, in its order: a `plot` written as one object is the one entry. */
export function plotEntries(spec: any): any[] {
    return listOf<any>(spec?.plot);
}

/** The pane *panes* gives view *index* of kind *kind*, or undefined. */
function paneOf(panes: ViewPanes | null | undefined, kind: 'map' | 'plot', index: number): ViewPane | undefined {
    return (panes ?? []).find((pane) => pane.kind === kind && pane.index === index);
}

/** The key autk-grammar knows map *index* by, from the panes of its document: its `id`, else its index. */
export function mapKey(panes: ViewPanes | null | undefined, index: number): string | number {
    return paneOf(panes, 'map', index)?.key ?? index;
}

/** The key autk-grammar knows plot *index* by, from the panes of its document: its `id`, else its `dataRef`. */
export function plotKey(panes: ViewPanes | null | undefined, index: number): string | undefined {
    const key = paneOf(panes, 'plot', index)?.key;
    return key === undefined ? undefined : String(key);
}

/**
 * The index of the map *mapId* names among *panes*, as autk-grammar addresses
 * one: a number by its index, a string by its `id`; -1 when it names none.
 */
export function mapIndexOf(panes: ViewPanes | null | undefined, mapId: unknown): number {
    const maps = (panes ?? []).filter((pane) => pane.kind === 'map');
    if (typeof mapId === 'number') return maps.some((pane) => pane.index === mapId) ? mapId : -1;
    if (typeof mapId === 'string') return maps.find((pane) => pane.id === mapId)?.index ?? -1;
    return -1;
}

/**
 * The plot of *spec* that *plotId* names (its `id`, else its `dataRef`), by
 * the panes of *spec*, with its index; null when it names none.
 */
export function plotEntryOf(spec: any, panes: ViewPanes | null | undefined, plotId: unknown): { index: number; entry: any } | null {
    const pane = (panes ?? []).find((each) => each.kind === 'plot' && each.key === plotId);
    const entry = pane ? plotEntries(spec)[pane.index] : undefined;
    return pane && entry !== undefined ? { index: pane.index, entry } : null;
}

/**
 * The element id of view *index* of kind *kind* in node *nodeId*: the first
 * map draws on `autk-grammar-map-<node>`, map k on `autk-grammar-map-<node>-<k>`,
 * and plots likewise. e2e paints every canvas whose id starts
 * `autk-grammar-map-` into its captures.
 */
export function viewElementId(nodeId: string, kind: 'map' | 'plot', index: number): string {
    const id = `autk-grammar-${kind}-${nodeId}`;
    return index === 0 ? id : `${id}-${index}`;
}

/** What a run made for its views: each view's element, by its kind and index, and each map's canvas. */
export type LaidOutViews = {
    /** The element view `index` of `kind` draws in. */
    element: (kind: 'map' | 'plot', index: number) => HTMLElement | null;
    /** The canvases the maps draw on, in map order. */
    canvases: HTMLCanvasElement[];
};

/** The element a view of *kind* draws in: a canvas for a map, a div that scrolls a plot larger than it. */
function viewElement(nodeId: string, kind: 'map' | 'plot', index: number): HTMLElement {
    const element = document.createElement(kind === 'map' ? 'canvas' : 'div');
    element.id = viewElementId(nodeId, kind, index);
    element.style.cssText = kind === 'map'
        ? 'display:block;width:100%;height:100%;'
        : 'width:100%;height:100%;overflow:auto;';
    return element;
}

/**
 * Put the views of *arrangement* in *wrapper*, emptied first, each in the
 * element it draws in. One view fills the wrapper. Several views each get a
 * pane, placed where autk-grammar's `arrangeViews` says: a grid of its `rows`
 * and `columns`, `gap` pixels apart, each pane at its `row` and `column`. A
 * pane is positioned, since autk-map puts a map's menu, legend and watermark
 * in its canvas's parent, and holds the view's `id`, when it has one, in
 * `data-view-id`.
 */
export function layOutPanes(wrapper: HTMLElement, nodeId: string, arrangement: ViewArrangement): LaidOutViews {
    while (wrapper.firstChild) wrapper.removeChild(wrapper.firstChild);
    const elements = new Map<string, HTMLElement>();
    const canvases: HTMLCanvasElement[] = [];
    const several = arrangement.panes.length > 1;
    const holder = several ? document.createElement('div') : wrapper;
    if (several) {
        holder.dataset.curioAutkViews = String(arrangement.panes.length);
        holder.style.cssText = [
            'display:grid', 'width:100%', 'height:100%',
            `grid-template-columns:repeat(${arrangement.columns}, minmax(0, 1fr))`,
            `grid-template-rows:repeat(${Math.max(arrangement.rows, 1)}, minmax(0, 1fr))`,
            `gap:${arrangement.gap}px`,
        ].join(';');
        wrapper.appendChild(holder);
    }
    for (const pane of arrangement.panes) {
        const element = viewElement(nodeId, pane.kind, pane.index);
        if (pane.id !== undefined) element.dataset.viewId = pane.id;
        if (several) {
            const slot = document.createElement('div');
            slot.dataset.curioAutkPane = `${pane.kind}-${pane.index}`;
            if (pane.id !== undefined) slot.dataset.viewId = pane.id;
            slot.style.cssText = [
                'position:relative', 'overflow:hidden', 'min-width:0', 'min-height:0',
                `grid-row:${pane.row + 1}`, `grid-column:${pane.column + 1}`,
            ].join(';');
            slot.appendChild(element);
            holder.appendChild(slot);
        } else {
            holder.appendChild(element);
        }
        elements.set(`${pane.kind}:${pane.index}`, element);
        if (pane.kind === 'map') canvases[pane.index] = element as HTMLCanvasElement;
    }
    return {
        element: (kind, index) => elements.get(`${kind}:${index}`) ?? null,
        canvases: canvases.filter(Boolean),
    };
}

/** On each element of a drawing that stays on the page while its node draws again (`holdInPlace`). */
export const HELD_DRAWING = 'data-curio-autk-held';

/**
 * Leave what *wrapper* shows where it is while its node draws again, out of
 * reach of the pointer and the keyboard, and of every lookup by a view's
 * element id or pane, which finds the views drawn again from now on. A held
 * view's id has an ending of its own, so a plot keeps the font Node.css gives
 * it by the start of its id. Returns the elements held.
 */
export function holdInPlace(wrapper: HTMLElement): HTMLElement[] {
    const held = Array.from(wrapper.children) as HTMLElement[];
    for (const element of held) {
        element.setAttribute(HELD_DRAWING, '');
        element.setAttribute('inert', '');
    }
    // The elements the views draw in alone: an id inside a plot's SVG is the plot's own.
    wrapper.querySelectorAll('canvas[id^="autk-grammar-"], div[id^="autk-grammar-"]').forEach((view) => { view.id += '--held'; });
    wrapper.querySelectorAll('[data-curio-autk-pane]').forEach((pane) => pane.removeAttribute('data-curio-autk-pane'));
    return held;
}

/**
 * A sheet over what *wrapper* shows, of its size, for a node to lay its views
 * out in (`layOutPanes`) and draw them unseen, until `showSheet`. Its opacity
 * hides what autk-map sets visible itself, a map's legend. It holds the views
 * from then on, a level below the wrapper, which Node.css knows by its mark.
 */
export function unseenSheet(wrapper: HTMLElement): HTMLElement {
    const sheet = document.createElement('div');
    sheet.dataset.curioAutkSheet = '';
    sheet.style.cssText = 'position:absolute;inset:0;visibility:hidden;opacity:0;';
    sheet.setAttribute('inert', '');
    wrapper.appendChild(sheet);
    return sheet;
}

/** Show *sheet* (`unseenSheet`), with the views drawn in it. */
export function showSheet(sheet: HTMLElement): void {
    sheet.style.removeProperty('visibility');
    sheet.style.removeProperty('opacity');
    sheet.removeAttribute('inert');
}

/**
 * The targets autk-grammar draws *spec*'s views in: the element of each map
 * and plot the run hands it, in its order, by the view's index in the
 * document as written (*kept*): one element is its id, several a list.
 */
export function viewTargets(
    nodeId: string,
    kept: { maps: readonly number[]; plots: readonly number[] },
): Record<string, string | string[]> {
    const targets: Record<string, string | string[]> = {};
    for (const kind of ['map', 'plot'] as const) {
        const ids = (kind === 'map' ? kept.maps : kept.plots).map((index) => viewElementId(nodeId, kind, index));
        if (ids.length > 0) targets[kind] = ids.length === 1 ? ids[0] : ids;
    }
    return targets;
}

/** The table of the map *entry*'s own picking layer: its first layer that picks (`isPick`), else its first. */
export function pickLayerOf(entry: any): string | undefined {
    const refs: any[] = Array.isArray(entry?.layerRefs) ? entry.layerRefs : [];
    return refs.find((ref) => ref?.isPick)?.dataRef ?? refs[0]?.dataRef;
}

/**
 * Which of a node's input tables a selection that names none of them lands on,
 * as a chart's names none: by its key, among *inputs*, theirs in their order.
 *
 * In a document of one map, the table of the layer marked `isPick`; with none
 * marked, the input's first table where the map draws it, else the table of
 * the map's first layer. In a document of one plot, the plot's. A table a pass
 * wrote stands for the input table whose rows it holds (*rowsOf*, by key). One
 * that holds none of theirs, as the buildings an impact pass counts, or that
 * the document loads itself, is none of them, and the selection lands nowhere
 * rather than on a row of another table. In a document of several views, the
 * table each of them alone would take it on, when that is one and the same, as
 * for a map beside a plot of the layer it picks; else the input's first.
 */
export function unnamedLandsOn(spec: any, inputs: readonly string[], rowsOf: (key: string) => string): string | undefined {
    const landsIn = (view: any, refs: any[]): string | undefined => {
        const drawn = refs.map((ref) => ({
            marked: Boolean(ref?.isPick), table: rowsOf(autkTableKey(autkWorkspaceOf(view), String(ref?.dataRef))),
        }));
        const lands = drawn.find(({ marked }) => marked) ?? drawn.find(({ table }) => table === inputs[0]) ?? drawn[0];
        return lands !== undefined && inputs.includes(lands.table) ? lands.table : undefined;
    };
    const each = [
        ...mapEntries(spec).map((map) => landsIn(map, listOf<any>(map?.layerRefs))),
        ...plotEntries(spec).map((plot) => landsIn(plot, [plot])),
    ];
    const agreed = each[0] !== undefined && each.every((table) => table === each[0]);
    return each.length === 1 || agreed ? each[0] : inputs[0];
}

/** A view a selection was made in: a map or a plot of the document, by its place among the views of its kind. */
export type DrawnView = { kind: 'map' | 'plot'; index: number; entry: any };

/** A layer a map of the document draws, with the map's index and entry. */
export type MapLayerRef = { index: number; entry: any; ref: any };

/** Every layer each map of *spec* draws, the maps in order and each map's layers in order. */
export function mapLayerRefs(spec: any): MapLayerRef[] {
    return mapEntries(spec).flatMap((entry, index) =>
        (Array.isArray(entry?.layerRefs) ? entry.layerRefs : []).map((ref: any) => ({ index, entry, ref })));
}

/**
 * The selections a node receives (`data.interactions`), by the view each is
 * for: those delivered on the node's own dot, for every view (`whole`), and
 * those delivered on a view's dot (`toView`, providers/flow/interactionRoutes),
 * for that view alone, by its pane (`<kind>:<index>`). A node of one view
 * takes a delivery on any dot as its own; a node of several drops one for a
 * view it does not have.
 */
export function receivedByView<T extends { toView?: unknown }>(
    incoming: readonly T[],
    panes: ViewPanes | null | undefined,
): { whole: T[]; byView: Map<string, T[]> } {
    const all = panes ?? [];
    const whole: T[] = [];
    const byView = new Map<string, T[]>();
    for (const selection of incoming) {
        const view = typeof selection?.toView === 'string' ? selection.toView : null;
        if (view === null || all.length <= 1) {
            whole.push(selection);
            continue;
        }
        const pane = all.find((each) => each.id === view);
        if (!pane) continue;
        const key = `${pane.kind}:${pane.index}`;
        byView.set(key, [...(byView.get(key) ?? []), selection]);
    }
    return { whole, byView };
}

/**
 * What a view of a node lights: a table on one of its maps, by the map's
 * index, the map tiles a map draws under its layers, by the title of its
 * basemap and the tiles' numbers, or one of its plots, by its key. A table
 * that a map draws marks of has, beside the positions autk-grammar takes for
 * it, those of each of its layers of marks (*marks*), by the layer's id.
 */
export type LitView =
    | { kind: 'map'; index: number; table: string; positions: number[]; marks?: Array<{ id: string; positions: number[] }> }
    | { kind: 'tiles'; index: number; title: string; positions: number[] }
    | { kind: 'plot'; plot: string; positions: number[] };

/** The key `lightViews` knows *view* by among what it last asked a grammar to light. */
export const litKey = (view: LitView): string => {
    if (view.kind === 'tiles') return `tiles:${view.index}`;
    return view.kind === 'map' ? `map:${view.index}:${view.table}` : `plot:${view.plot}`;
};

/**
 * Ask *grammar* to light each of *views* that lights other positions than it
 * did when it was last asked, by *lit* (each view's positions, by its key; a
 * view it holds nothing of is asked as one never lit): each map's table on its
 * own map alone, by the map's index, so two maps of one table light only
 * their own rows, and each plot by its key. Every clear comes before any
 * light. autk-grammar carries a selection set on a plot to the map layers its
 * `links` join it to, and one lit on a map to the plots linked to it, so a
 * view whose own positions did not change is not asked again, and a clear
 * never undoes what a view's light carried on to another.
 *
 * autk-grammar finds the marks of a row in the other layers of its table by
 * the one that picks, where the row can have none. So each layer of marks is
 * then lit at its own positions, on the map itself.
 *
 * Map tiles are lit on the map itself: autk-grammar reads a basemap's title as
 * a table's name when any map has a layer of that name.
 */
export function lightViews(grammar: any, views: readonly LitView[], lit: Map<string, string>): void {
    const asked = new Map<string, LitView>();
    for (const view of views) if (!asked.has(litKey(view))) asked.set(litKey(view), view);
    const marksOf = (view: LitView) => (view.kind === 'map' && view.marks) || [];
    const shows = (view: LitView) => JSON.stringify(marksOf(view).length > 0 ? [view.positions, marksOf(view)] : view.positions);
    const isLit = (view: LitView) => [view, ...marksOf(view)].some(({ positions }) => positions.length > 0);
    const changed = [...asked.values()].filter((view) => lit.get(litKey(view)) !== shows(view));
    const call = (view: LitView) => {
        if (view.kind === 'tiles') {
            grammarMaps(grammar)[view.index]?.setSelection?.(view.title, view.positions);
        } else if (view.kind === 'map') {
            if (view.positions.length === 0) grammar?.clearHighlightOnMap?.(view.table, view.index);
            else grammar?.highlightOnMap?.(view.table, view.positions, view.index);
            for (const { id, positions } of marksOf(view)) grammarMaps(grammar)[view.index]?.setSelection?.(id, positions);
        } else if (view.positions.length === 0) {
            grammar?.clearHighlightOnPlot?.(view.plot);
        } else {
            grammar?.setPlotSelection?.(view.plot, view.positions);
        }
    };
    for (const view of changed) if (!isLit(view)) call(view);
    for (const view of changed) if (isLit(view)) call(view);
    for (const view of changed) lit.set(litKey(view), shows(view));
}
