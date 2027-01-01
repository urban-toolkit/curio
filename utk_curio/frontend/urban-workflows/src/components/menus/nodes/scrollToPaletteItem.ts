import { PALETTE_ITEM_ATTR, railPaletteRootId, type RailPaletteItem } from "./toolsPaletteDismiss";

/** The most frames an item's row is waited for: a palette draws its rows once
 *  it opens, and a fork family's once it shows the package they are of. */
const MOST_FRAMES = 48;

/** The row the rail last showed for a node, which it draws marked (ToolsMenu.module.css). */
const REVEALED_ATTR = "data-curio-revealed";

/** Mark *row* as the one a node asked for, until another is, or its palette closes. */
export function markRevealed(row: HTMLElement): void {
    document.querySelectorAll(`[${REVEALED_ATTR}]`).forEach((other) => other.removeAttribute(REVEALED_ATTR));
    row.setAttribute(REVEALED_ATTR, "true");
}

/**
 * Scroll the tool rail to the tile or row of *item* and mark it, once it is
 * drawn, with the section it is in open. Returns what ends the wait.
 */
export function scrollToPaletteItem({ palette, item }: RailPaletteItem): () => void {
    let frame = 0;
    const look = (left: number) => {
        const rows = document
            .getElementById(railPaletteRootId(palette))
            ?.querySelectorAll<HTMLElement>(`[${PALETTE_ITEM_ATTR}]`);
        const row = Array.from(rows ?? []).find((one) => one.getAttribute(PALETTE_ITEM_ATTR) === item);
        if (row) {
            const section = row.closest("details");
            if (section) section.open = true;
            row.scrollIntoView({ behavior: "smooth", block: "center" });
            markRevealed(row);
        } else if (left > 0) {
            frame = window.requestAnimationFrame(() => look(left - 1));
        }
    };
    frame = window.requestAnimationFrame(() => look(MOST_FRAMES));
    return () => window.cancelAnimationFrame(frame);
}
