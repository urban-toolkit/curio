/**
 * Curio's two font tokens (curioTokens.css) read in code, for what takes a
 * font as text and cannot read a CSS variable: Monaco measures its glyphs in
 * elements of its own and caches them by the family's name, and a Vega chart
 * draws on a canvas.
 */

export type FontToken = "--curio-font-family" | "--curio-font-mono";

const read = new Map<FontToken, string>();

/**
 * *token*'s font stack as the page holds it. The tokens never change while a
 * page is open, so the first real read is kept. Where no stylesheet holds the
 * token (Jest), the variable itself, which a style can still use.
 */
export function fontToken(token: FontToken): string {
  const known = read.get(token);
  if (known) return known;
  const value =
    typeof document === "undefined"
      ? ""
      : getComputedStyle(document.documentElement).getPropertyValue(token).trim();
  if (!value) return `var(${token})`;
  read.set(token, value);
  return value;
}

/** The first family a font stack names, unquoted. */
export function firstFamily(stack: string): string {
  return (stack.split(",")[0] ?? "").trim().replace(/^["']|["']$/g, "");
}

/** The weights code is set in (fonts.css declares Source Code Pro at both). */
const CODE_WEIGHTS = [400, 600];

const pageFonts = (): FontFaceSet | undefined => (typeof document === "undefined" ? undefined : document.fonts);

/**
 * Starts loading the code font, as every page does when it opens: before any
 * text on it needs the font, and whether or not it has a code editor.
 */
export function loadTheCodeFont(
  fonts: FontFaceSet | undefined = pageFonts(),
  codeStack: string = fontToken("--curio-font-mono"),
): void {
  const family = firstFamily(codeStack);
  if (!fonts || !family) return;
  for (const weight of CODE_WEIGHTS) {
    void fonts.load(`${weight} 13px "${family}"`).catch(() => undefined);
  }
}

/**
 * Monaco measures its glyphs when an editor starts and keeps the widths for
 * every editor of that font. An editor started before the code font loaded
 * keeps a fallback's widths, so its caret and selections drift from the text
 * once the font draws. *remeasure* (`monaco.editor.remeasureFonts`) runs each
 * time a face of it lands: a weight, or a subset that loads when text first
 * needs it. A face that landed before Monaco came is measured as it is.
 */
export function remeasureWhenTheCodeFontLoads(
  remeasure: () => void,
  fonts: FontFaceSet | undefined = pageFonts(),
  codeStack: string = fontToken("--curio-font-mono"),
): void {
  const family = firstFamily(codeStack);
  if (!fonts || !family) return;
  fonts.addEventListener("loadingdone", (event) => {
    const faces = (event as FontFaceSetLoadEvent).fontfaces ?? [];
    if (faces.some((face) => firstFamily(face.family) === family)) remeasure();
  });
}
