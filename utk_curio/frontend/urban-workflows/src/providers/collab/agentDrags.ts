/**
 * An agent's drag on the canvas, as every tab plays it.
 *
 * An agent at work is a peer of the dataflow's doc, run by the server, with an
 * awareness state of its own: its `user` names it and holds its `agent`, with
 * its `category`. While it drags something onto the canvas, its state holds
 *
 * - `carrying`: `{id, kind, from, onto, node: {type, label, id}, ms}`, the drag;
 * - `pointer`: `{x, y, t}` in flow coordinates (`cursors.ts`), its drop point.
 *
 * `kind` is `add` (a node dragged in from the menu or a drawer), `move` (a node
 * dragged to a new place) or `onto` (a card dropped onto the node `onto`).
 * `from` is where it starts: a palette's item, `{palette, item}`, or a node's
 * place, `{node, x, y}`. `node` is the type and label of what it drags, and for
 * an add the id of the node it brings, when the state names one; `ms` is how
 * long the drag takes, and `id` names this one drag. The server sets both
 * fields as the drag starts, waits `ms`, writes its change and clears them: its
 * drop ends.
 *
 * Each tab starts the drag from its own page (`dragStart`):
 *
 * - a palette's item, named as `RAIL_PALETTES` names its palette, starts at its
 *   card in an open catalog drawer, else at its tile or row in the open
 *   palette, else at the rail's edge beside that palette's button;
 * - a node's place starts at the node, where this tab's canvas has it.
 *
 * Its cursor, in the agent's category tint with its name, carries a ghost of
 * what it drags from there to the drop point in `ms`: a copy of the tile, row or
 * card as it looks, else the node's outline. It holds the ghost by its top-left
 * corner, so the drop point is where the node's top-left lands, as for a node a
 * person drops. Under reduced motion it waits at the drop point instead. The
 * time is this tab's, from when the drag arrived: another machine's clock can be
 * off by minutes.
 *
 * So a drag can still be on its way when its change lands: its message came
 * late, or this tab read it late. Once this tab's canvas holds the node an add
 * brings (`node.id`), the cursor is at the drop point, in the drawing that adds
 * the node, never a few pixels short of it. A drag whose drop ends on its way
 * goes to its drop point too. Either stays there until a frame has drawn it
 * there (in a tab that draws none, FRAME_WAIT_MS), and its agent's next drag
 * waits until then, so the agent keeps one cursor. A drag its agent's next drag
 * replaces, one whose agent leaves and one under reduced motion go at once. A
 * drag whose drop ends while it still waits behind another was never shown,
 * and goes as its drop ends: only the drag shown waits at its drop point, so
 * in a tab that draws no frame an agent's drags never pile up.
 *
 * A canvas no doc binds (its tab's join has not come yet, or was refused) has
 * no awareness to read: there, a run's `change` event says what each drag
 * looked like, and the change plays it as the room's tabs saw it
 * (`playChangeDrag`) before it lands.
 */
import {
    PALETTE_ATTR,
    PALETTE_ITEM_ATTR,
    TOOLS_PALETTE_DROPDOWN_ATTR,
    railPaletteRootId,
} from "../../components/menus/nodes/toolsPaletteDismiss";
import { agentCategoryKey } from "../../components/menus/nodes/agentsPalette/agentCategoryStyle";
import { MINIMIZED_NODE_HEIGHT, MINIMIZED_NODE_WIDTH } from "../../constants";
import { resolveNodeBoxSize } from "../../utils/nodeBoxSize";
import { CARRYING_FIELD, flowPointOf, pointerOf, type Point, type ViewTransform } from "./cursors";
import { colorOf, nameOf, type PresenceState } from "./presence";

/** How long a drag takes when its state does not say. */
export const DRAG_MS = 500;
/** The longest drag a state can ask for. */
const LONGEST_DRAG_MS = 10_000;
/** The longest a drag waits at its drop point for a frame to draw it there:
 *  a tab in the background draws none. */
export const FRAME_WAIT_MS = 1_000;

/** Marks the layer the drags are drawn in, whose ghosts are no drag's start. */
export const AGENT_DRAGS_ATTR = "data-agent-drags";

export type DragKind = "add" | "move" | "onto";
const KINDS: readonly string[] = ["add", "move", "onto"];

/** A palette's item: a node type, a dataset or group id, a model's package id. */
export interface PaletteItem {
    palette: string;
    item: string;
}

/** A node's place: the node, and its top-left in flow coordinates. Either can
 *  be missing, not both. */
export interface NodePlace {
    node: string | null;
    point: Point | null;
}

export interface Carrying {
    id: string;
    kind: DragKind;
    from: PaletteItem | NodePlace;
    /** The node a card is dropped onto (`kind` `onto`). */
    onto: string | null;
    /** What it drags, which its outline names, and for an add the node it
     *  brings, when its state names one. */
    node: { type: string; label: string; id: string | null };
    ms: number;
}

function finite(value: unknown): value is number {
    return typeof value === "number" && Number.isFinite(value);
}

function word(value: unknown): string | null {
    return typeof value === "string" && value !== "" ? value : null;
}

export function isPaletteItem(from: Carrying["from"]): from is PaletteItem {
    return "palette" in from;
}

function fromOf(raw: unknown): Carrying["from"] | null {
    if (!raw || typeof raw !== "object") return null;
    const { palette, item, node, x, y } = raw as Record<string, unknown>;
    const name = word(palette);
    const id = word(item);
    if (name && id) return { palette: name, item: id };
    const place: NodePlace = { node: word(node), point: finite(x) && finite(y) ? { x, y } : null };
    return place.node || place.point ? place : null;
}

/** The drag a state holds, or null when it holds none, or nothing a drag can
 *  be: a state comes from another peer. */
export function carryingOf(state: PresenceState | null | undefined): Carrying | null {
    const raw = (state as { [CARRYING_FIELD]?: unknown } | null | undefined)?.[CARRYING_FIELD];
    if (!raw || typeof raw !== "object") return null;
    const { id, kind, from, onto, node, ms } = raw as Record<string, unknown>;
    const key = word(id) ?? (finite(id) ? String(id) : null);
    const start = fromOf(from);
    if (key === null || typeof kind !== "string" || !KINDS.includes(kind) || !start) return null;
    const dragged = (node && typeof node === "object" ? node : {}) as Record<string, unknown>;
    return {
        id: key,
        kind: kind as DragKind,
        from: start,
        onto: word(onto),
        node: { type: word(dragged.type) ?? "", label: word(dragged.label) ?? "", id: word(dragged.id) },
        ms: finite(ms) && ms >= 0 ? Math.min(ms, LONGEST_DRAG_MS) : DRAG_MS,
    };
}

/** The category tint of an agent: its badge's, through the same key. */
export function agentTint(category: string | null | undefined): string {
    return `var(--curio-category-agent-${agentCategoryKey(category)}-fg)`;
}

/** The color a drag is drawn in: its agent's category tint, or a person's own
 *  color for a state that names no agent. */
function dragColor(clientId: number, state: PresenceState): string {
    const agent = (state.user as { agent?: unknown } | undefined)?.agent;
    if (!agent || typeof agent !== "object") return colorOf(clientId, state);
    const category = (agent as { category?: unknown }).category;
    return agentTint(typeof category === "string" ? category : null);
}

// ── Where a drag starts ─────────────────────────────────────────────────────

/** What a drag carries: a copy of what it starts from, the size it has on the
 *  page, or the outline of its node, in flow units. */
export type DragGhost =
    | { kind: "copy"; element: HTMLElement; width: number; height: number }
    | { kind: "outline"; width: number; height: number; label: string };

export interface DragStart {
    /**
     * Where it starts. A point of the page (a card, a tile, the rail's edge)
     * stays where it is as the view moves; a point of the dataflow (a node's
     * place) moves with it. Null when this tab shows nothing to start from:
     * the drag then waits at its drop point.
     */
    at: (Point & { on: "page" | "dataflow" }) | null;
    /** What it starts from: `card`, `tile`, `rail`, `node`, or `drop` for none. */
    from: "card" | "tile" | "rail" | "node" | "drop";
    ghost: DragGhost;
}

/** What a drag's start reads of this tab. */
export interface StartPage {
    document: Document;
    /** The box this tab's canvas has of node *id*, in flow coordinates. */
    nodeBox(id: string): (Point & { width: number; height: number }) | null;
}

function clips(overflow: string): boolean {
    return overflow !== "" && overflow !== "visible";
}

/** Whether *element* is on the page to start from: drawn, not in a drawer that
 *  is closing, and not scrolled out of the list that holds it. */
function shown(element: HTMLElement): boolean {
    if (element.closest(`[aria-hidden="true"], [inert], [${AGENT_DRAGS_ATTR}]`)) return false;
    const box = element.getBoundingClientRect();
    if (!(box.width > 0 && box.height > 0)) return false;
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const view = element.ownerDocument.defaultView;
    for (let up = element.parentElement; up && view; up = up.parentElement) {
        const style = view.getComputedStyle(up);
        if (!clips(style.overflowX) && !clips(style.overflowY)) continue;
        const frame = up.getBoundingClientRect();
        if (!(frame.width > 0 && frame.height > 0)) continue;
        if (x < frame.left || x > frame.right || y < frame.top || y > frame.bottom) return false;
    }
    return true;
}

/** An item without the major a node type can carry (`@1`): a palette's tiles
 *  name types with it, a dataflow's nodes without. */
function unversioned(item: string): string {
    return item.replace(/@\d+$/, "");
}

/** Whether an element naming *named* (its `data-palette-item`, items apart by
 *  spaces) names *item*, in either spelling of a node type. */
function namesItem(named: string, item: string): boolean {
    const wanted = unversioned(item);
    return named.split(/\s+/).some((one) => one === item || unversioned(one) === wanted);
}

/** The element that shows *from* on this tab's page, if one does: its card in
 *  an open drawer, which is in front of the rail, else its tile or row in an
 *  open palette. */
function shownItem(page: StartPage, from: PaletteItem): { element: HTMLElement; where: "card" | "tile" } | null {
    let tile: HTMLElement | null = null;
    for (const element of Array.from(page.document.querySelectorAll<HTMLElement>(`[${PALETTE_ITEM_ATTR}]`))) {
        if (element.getAttribute(PALETTE_ATTR) !== from.palette) continue;
        if (!namesItem(element.getAttribute(PALETTE_ITEM_ATTR) ?? "", from.item)) continue;
        if (!shown(element)) continue;
        if (!element.closest(`[${TOOLS_PALETTE_DROPDOWN_ATTR}]`)) return { element, where: "card" };
        tile ??= element;
    }
    return tile ? { element: tile, where: "tile" } : null;
}

/** The rail's edge beside *palette*'s button: a closed palette's root is its
 *  button. */
function railEdge(page: StartPage, palette: string): Point | null {
    const root = page.document.getElementById(railPaletteRootId(palette));
    if (!root) return null;
    const box = root.getBoundingClientRect();
    if (!(box.width > 0 && box.height > 0)) return null;
    return { x: box.right, y: box.top + box.height / 2 };
}

function transparent(color: string): boolean {
    return color === "" || color === "transparent" || /^rgba\(.*,\s*0\)$/.test(color);
}

/** What a copy reads of the look *element* takes from where it is. */
const INHERITED = ["color", "font-family", "font-size", "font-weight", "line-height", "letter-spacing"];

/**
 * A copy of *element* as it looks on the page, for a ghost: its size, the
 * text style it inherits, and the background it is drawn on when it has none
 * of its own (a palette's tile is drawn on its panel). The copy names nothing,
 * so no selector, id lookup or tooltip finds it, and nothing in it takes the
 * focus or a click.
 */
export function ghostCopy(element: HTMLElement): HTMLElement {
    const copy = element.cloneNode(true) as HTMLElement;
    for (const part of [copy, ...Array.from(copy.querySelectorAll<HTMLElement>("*"))]) {
        for (const { name } of Array.from(part.attributes)) {
            if (
                name === "id" || name === "name" || name === "for" || name === "tabindex" || name === "draggable"
                || name === "href" || name === "title" || name === "role"
                || name.startsWith("data-") || name.startsWith("aria-")
            ) {
                part.removeAttribute(name);
            }
        }
    }
    copy.setAttribute("inert", "");
    const box = element.getBoundingClientRect();
    const view = element.ownerDocument.defaultView;
    if (view) {
        const style = view.getComputedStyle(element);
        for (const property of INHERITED) copy.style.setProperty(property, style.getPropertyValue(property));
        if (transparent(style.backgroundColor)) {
            for (let up = element.parentElement; up; up = up.parentElement) {
                const under = view.getComputedStyle(up).backgroundColor;
                if (!transparent(under)) {
                    copy.style.backgroundColor = under;
                    break;
                }
            }
        }
    }
    copy.style.boxSizing = "border-box";
    copy.style.margin = "0";
    copy.style.width = `${box.width}px`;
    copy.style.height = `${box.height}px`;
    return copy;
}

/** The outline's size for a drag with no node of this tab's to outline: the
 *  box the node it adds takes, or a node's chip for a card dropped onto one. */
function outlineSize(carrying: Carrying): { width: number; height: number } {
    if (carrying.kind === "onto") return { width: MINIMIZED_NODE_WIDTH, height: MINIMIZED_NODE_HEIGHT };
    return resolveNodeBoxSize({ type: carrying.node.type });
}

/** Where *carrying* starts on this tab's *page*, and what it carries. */
export function dragStart(carrying: Carrying, page: StartPage): DragStart {
    const label = carrying.node.label;
    const from = carrying.from;
    if (!isPaletteItem(from)) {
        const box = from.node ? page.nodeBox(from.node) : null;
        const at = box ?? from.point;
        // A node React Flow has not measured yet has no size of its own.
        const size = box && box.width > 0 && box.height > 0 ? box : outlineSize(carrying);
        return {
            at: at ? { x: at.x, y: at.y, on: "dataflow" } : null,
            from: at ? "node" : "drop",
            ghost: { kind: "outline", width: size.width, height: size.height, label },
        };
    }
    const shownFrom = shownItem(page, from);
    if (shownFrom) {
        const box = shownFrom.element.getBoundingClientRect();
        return {
            at: { x: box.left, y: box.top, on: "page" },
            from: shownFrom.where,
            ghost: { kind: "copy", element: ghostCopy(shownFrom.element), width: box.width, height: box.height },
        };
    }
    const ghost: DragGhost = { kind: "outline", ...outlineSize(carrying), label };
    const edge = railEdge(page, from.palette);
    return edge ? { at: { ...edge, on: "page" }, from: "rail", ghost } : { at: null, from: "drop", ghost };
}

// ── Playing it ──────────────────────────────────────────────────────────────

/** A drag as this tab plays it. */
export interface PlayedDrag {
    /** The peer's client and the drag's id. */
    key: string;
    clientId: number;
    carrying: Carrying;
    /** Its drop point, in flow coordinates. */
    drop: Point;
    name: string;
    color: string;
    /** When it arrived, by this tab's clock. */
    seenAt: number;
    start: DragStart;
    /** Under reduced motion: it waits at its drop point. */
    still: boolean;
    /** At its drop point before its motion ends: this tab's canvas holds the
     *  node it adds, or its drop ended on its way. */
    landed: boolean;
}

/**
 * Every other peer's drag, from the states that carry one, each with its start
 * in this tab, read once, when it arrives.
 *
 * A drag at its drop point before its motion ends (`landed`) stays there once
 * its drop ends, until this tab says a frame has drawn it there (`drawn`), and
 * its peer's next drag waits behind it. One whose drop ends while it waits
 * behind another goes then, never shown: one drag per peer lingers at most.
 */
export class DragTracker {
    private readonly playing = new Map<string, PlayedDrag>();
    /** The drags whose drop ended while they wait for a frame to draw them at
     *  their drop point: of each peer's, the one shown, if any. */
    private readonly lingering = new Set<string>();
    /** The landed drags a frame has drawn at their drop point. */
    private readonly drawnThere = new Set<string>();
    private shown: PlayedDrag[] = [];

    constructor(
        private readonly startOf: (carrying: Carrying) => DragStart,
        private readonly reducedMotion: () => boolean = () => false,
        /** Whether this tab's canvas holds the node *carrying* adds. */
        private readonly arrived: (carrying: Carrying) => boolean = () => false,
    ) {}

    /** The drags *others* hold at *now*, and those that wait at their drop
     *  point, one per peer, in client order. */
    read(others: ReadonlyArray<readonly [number, PresenceState]>, now: number): PlayedDrag[] {
        const present = new Set<number>();
        const held = new Map<number, string>();
        for (const [clientId, state] of others) {
            present.add(clientId);
            const carrying = carryingOf(state);
            const drop = pointerOf(state);
            if (!carrying || !drop) continue;
            const key = `${clientId}:${carrying.id}`;
            held.set(clientId, key);
            this.lingering.delete(key);
            const known = this.playing.get(key);
            const still = known ? known.still : this.reducedMotion();
            this.playing.set(key, {
                key,
                clientId,
                carrying,
                drop: { x: drop.x, y: drop.y },
                name: nameOf(state),
                color: dragColor(clientId, state),
                seenAt: known ? known.seenAt : now,
                start: known ? known.start : this.startOf(carrying),
                still,
                landed: !still && (known?.landed === true || (carrying.kind === "add" && this.arrived(carrying))),
            });
        }
        for (const drag of Array.from(this.playing.values())) {
            if (held.get(drag.clientId) === drag.key) continue;
            if (this.goes(drag, present, held, now)) {
                this.forget(drag.key);
            } else {
                this.lingering.add(drag.key);
                if (!drag.landed) this.playing.set(drag.key, { ...drag, landed: true });
            }
        }
        // One drag per peer, the first it began: one waiting at its drop point
        // holds its next one back.
        const peers = new Set<number>();
        const drags: PlayedDrag[] = [];
        for (const drag of this.playing.values()) {
            if (peers.has(drag.clientId)) continue;
            peers.add(drag.clientId);
            drags.push(drag);
        }
        this.shown = drags.sort((a, b) => a.clientId - b.clientId);
        return this.shown;
    }

    /** Whether *drag*, whose drop ended, goes now rather than wait at its drop
     *  point for a frame to draw it there. */
    private goes(drag: PlayedDrag, present: ReadonlySet<number>, held: ReadonlyMap<number, string>, now: number): boolean {
        // Its peer left, or it waits at its drop point all along.
        if (!present.has(drag.clientId) || drag.still) return true;
        // Its peer's next drag replaced it.
        if (held.has(drag.clientId) && !this.lingering.has(drag.key)) return true;
        // It waited behind its peer's drag at its drop point, so no frame drew
        // it: it goes as its drop ends. `shown` is the last read's, and a
        // peer's first drag stays its first until it is forgotten, so a drag
        // the last read did not show was never shown.
        if (!this.shown.some((one) => one.key === drag.key)) return true;
        if (this.drawnThere.has(drag.key)) return true;
        // Its motion was over, as it was for every drag before.
        const ends = motionEndsAt(drag);
        return !drag.landed && (ends === null || now >= ends);
    }

    private forget(key: string): void {
        this.playing.delete(key);
        this.lingering.delete(key);
        this.drawnThere.delete(key);
    }

    /** The keys of the landed drags shown that no frame has drawn at their drop
     *  point yet. */
    awaitingFrame(): string[] {
        return this.shown.filter((drag) => drag.landed && !this.drawnThere.has(drag.key)).map((drag) => drag.key);
    }

    /** A frame has drawn the drags *keys* at their drop point: each goes as its
     *  drop ends, or at the next read if it ended. */
    drawn(keys: readonly string[]): void {
        for (const key of keys) {
            if (this.playing.has(key)) this.drawnThere.add(key);
        }
    }

    /** Whether a drag on its way adds a node this tab's canvas may take: a
     *  change to the canvas's nodes can land it. */
    waitsForNode(): boolean {
        for (const drag of this.playing.values()) {
            if (!drag.still && !drag.landed && drag.carrying.kind === "add" && drag.carrying.node.id !== null) return true;
        }
        return false;
    }
}

/** When *drag*'s motion ends, by this tab's clock: null when it does not move. */
export function motionEndsAt(drag: PlayedDrag): number | null {
    return drag.still || drag.landed || !drag.start.at ? null : drag.seenAt + drag.carrying.ms;
}

/** Slow out of the start and into the drop, as a hand moves. */
function eased(done: number): number {
    return done < 0.5 ? 4 * done * done * done : 1 - (-2 * done + 2) ** 3 / 2;
}

/**
 * Where *drag*'s cursor is at *now*, in flow coordinates, on a canvas whose
 * top-left is at *origin* on the page and that shows *view*: on its way from
 * its start to its drop point, and at the drop point once its `ms` are over or
 * it landed there.
 */
export function dragPoint(drag: PlayedDrag, now: number, origin: Point, view: ViewTransform): Point {
    const at = drag.start.at;
    const ends = motionEndsAt(drag);
    if (!at || ends === null || now >= ends) return drag.drop;
    const start = at.on === "dataflow" ? at : flowPointOf(at, origin, view);
    const part = eased(Math.max(0, (now - drag.seenAt) / drag.carrying.ms));
    return { x: start.x + (drag.drop.x - start.x) * part, y: start.y + (drag.drop.y - start.y) * part };
}

// ── A drag a run's change event says, on a canvas no doc binds ─────────────

/** The drags of changes being played, as the states a peer's awareness would
 *  hold: one per agent, under a client id no tab holds. */
let changeStates: ReadonlyArray<readonly [number, PresenceState]> = [];
const changeListeners = new Set<() => void>();
/** A client id for each agent, by its participant id: below 0, which no tab's is. */
const agentClients = new Map<string, number>();

/** The drags a canvas no doc binds plays from runs' change events now. */
export function changeDragStates(): ReadonlyArray<readonly [number, PresenceState]> {
    return changeStates;
}

export function subscribeChangeDrags(listener: () => void): () => void {
    changeListeners.add(listener);
    return () => {
        changeListeners.delete(listener);
    };
}

function publishChangeStates(next: ReadonlyArray<readonly [number, PresenceState]>): void {
    changeStates = next;
    changeListeners.forEach((listener) => listener());
}

/**
 * Play *dragged*, the drag a run's `change` event says the agent played before
 * its change landed (its `user`, its `pointer` at the drop point and what it
 * was `carrying`, as its state in the room held them), on a canvas no doc
 * binds: the drag layer draws it as it draws a peer's, from this tab's own
 * start, for its `ms`; then *dropped* is called, as the drop ends. A drag that
 * says nothing a drag can be is no drag: *dropped* is called at once. How long
 * it plays, in ms.
 */
export function playChangeDrag(dragged: unknown, dropped: () => void): number {
    const raw = (dragged && typeof dragged === "object" ? dragged : {}) as Record<string, unknown>;
    const state = { user: raw.user, pointer: raw.pointer, [CARRYING_FIELD]: raw[CARRYING_FIELD] } as PresenceState;
    const carrying = carryingOf(state);
    const drop = pointerOf(state);
    if (!carrying || !drop) {
        dropped();
        return 0;
    }
    const who = String((raw.user as { participant_id?: unknown } | undefined)?.participant_id ?? "agent");
    if (!agentClients.has(who)) agentClients.set(who, -(agentClients.size + 1));
    const clientId = agentClients.get(who)!;
    const played: readonly [number, PresenceState] = [clientId, { ...state, pointer: { ...drop, t: Date.now() } }];
    publishChangeStates([...changeStates.filter(([id]) => id !== clientId), played]);
    setTimeout(() => {
        publishChangeStates(changeStates.filter((entry) => entry !== played));
        dropped();
    }, carrying.ms);
    return carrying.ms;
}

/** Whether two lists of drags draw the same. */
export function sameDrags(a: readonly PlayedDrag[], b: readonly PlayedDrag[]): boolean {
    if (a.length !== b.length) return false;
    return a.every((drag, i) => {
        const other = b[i];
        return drag.key === other.key && drag.drop.x === other.drop.x && drag.drop.y === other.drop.y
            && drag.name === other.name && drag.color === other.color && drag.landed === other.landed;
    });
}
