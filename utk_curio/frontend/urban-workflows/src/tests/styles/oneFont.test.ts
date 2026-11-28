import fs from "fs";
import path from "path";

/**
 * One font for words and one for code, across Curio (the owner, 11-28: "is
 * everything in Curio using Rubik or something else? This should be
 * standardized").
 *
 * Every font a stylesheet or a style in code names is one of the two tokens of
 * curioTokens.css, `var(--curio-font-family)` for words (Rubik) and
 * `var(--curio-font-mono)` for code (Source Code Pro), or `inherit`, the
 * parent's. A `font` shorthand gives its sizes and weights, then one token. A
 * family is named only in the tokens and in fonts.css's @font-face rules: the
 * fonts Curio ships; a user's visualization keeps its own font
 * (`VISUALIZATION_FONTS`). In code, a font handed to something that cannot read a
 * CSS variable, as Monaco measures its glyphs in elements of its own and a
 * Vega chart draws on a canvas, is read from a token with `fontToken`.
 *
 * Fonts Material UI picks for itself are out of a stylesheet's reach: the
 * app's root theme makes them inherit, and the e2e test of rendered fonts
 * (test_one_font_e2e.py) reads them on the page.
 */

const SRC = path.resolve(__dirname, "../..");
const FONTS_CSS = path.join(SRC, "styles", "fonts.css");
const TOKENS_CSS = path.join(SRC, "styles", "curioTokens.css");
const FONT_FILES = path.join(SRC, "assets", "fonts");

const TOKENS = new Set(["var(--curio-font-family)", "var(--curio-font-mono)"]);
const SKIP_DIRS = new Set(["node_modules", "dist", "assets", "tests"]);

/**
 * Users' visualizations keep their own fonts, as a Vega-Lite chart's text
 * names sans-serif and an Autark map's controls system-ui. An Autark plot
 * names none for some of its axis titles, which take the system font from the
 * plot's element (Node.css), as they took it from the page before.
 */
const VISUALIZATION_FONTS = new Map([["components/Node.css", "system-ui, sans-serif"]]);

function sources(dir: string = SRC, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name)) sources(full, out);
    } else if (/\.(css|tsx?)$/.test(entry.name) && !entry.name.endsWith(".d.ts")) {
      out.push(full);
    }
  }
  return out;
}

const rel = (file: string) => path.relative(SRC, file).split(path.sep).join("/");

/** *source* with its comments blanked, its lines kept where they were. */
function withoutComments(source: string, css: boolean): string {
  const blank = (text: string) => text.replace(/[^\n]/g, " ");
  if (css) return source.replace(/\/\*[\s\S]*?\*\//g, blank);
  // In code, a block comment opens where code can stop (not the `/*` of
  // `image/*` or a glob in a string), and a line comment is not the `//` of a
  // URL or of a word in a string.
  return source
    .replace(/(^|[\s({[,;=>!&|?:])(\/\*[\s\S]*?\*\/)/g, (_match, lead: string, comment: string) => lead + blank(comment))
    .replace(/(^|[^:\\"'`\w])(\/\/[^\n]*)/gm, (_match, lead: string, comment: string) => lead + blank(comment));
}

const lineOf = (text: string, index: number) => text.slice(0, index).split("\n").length;

const strip = (value: string) => value.replace(/\s*!important\s*$/, "").trim();

/** A CSS `font-family` value Curio allows: a token, or `inherit`. */
export function allowedFamily(value: string): boolean {
  const v = strip(value);
  return v === "inherit" || TOKENS.has(v);
}

/** Sizes, a line height, a style or a weight: what a `font` shorthand gives before its family. */
const SHORTHAND_PART =
  /^(?:normal|italic|oblique|small-caps|bold|bolder|lighter|\d+(?:\.\d+)?(?:px|em|rem|%)?(?:\/(?:\d+(?:\.\d+)?(?:px|em|rem|%)?|normal))?)$/;

/** A CSS `font` shorthand Curio allows: `inherit`, or its sizes and weights and then one token. */
export function allowedShorthand(value: string): boolean {
  const v = strip(value);
  if (v === "inherit") return true;
  const parts = v.split(/\s+/);
  const family = parts.pop() ?? "";
  return TOKENS.has(family) && parts.length > 0 && parts.every((part) => SHORTHAND_PART.test(part));
}

/** A font read from a token in code, as `fontToken` reads one. */
const FONT_TOKEN_CALL = /^fontToken\(\s*["'](?:--curio-font-family|--curio-font-mono)["']\s*\)$/;

/** A value code gives a `fontFamily` or a `font`: a string Curio allows, or a token read with `fontToken`. */
export function allowedInCode(property: string, expression: string): boolean {
  const v = expression.trim().replace(/;$/, "").trim();
  const literal = /^(["'`])([^"'`$]*)\1$/.exec(v);
  if (literal) return property === "font" ? allowedShorthand(literal[2]) : allowedFamily(literal[2]);
  return FONT_TOKEN_CALL.test(v);
}

/** Every font *file* names that Curio does not allow, as `file:line: what`. */
export function strays(file: string, source: string): string[] {
  const css = file.endsWith(".css");
  let text = withoutComments(source, css);
  const out: string[] = [];
  const at = (index: number, what: string) => out.push(`${rel(file)}:${lineOf(text, index)}: ${what}`);
  if (file === FONTS_CSS) {
    // The fonts Curio ships: the one place a family is declared.
    text = text.replace(/@font-face\s*\{[^}]*\}/g, (block) => block.replace(/[^\n]/g, " "));
  }
  for (const match of text.matchAll(/@font-face/g)) {
    at(match.index ?? 0, "@font-face outside styles/fonts.css");
  }
  if (css) {
    for (const match of text.matchAll(/(?<![\w-])(font-family|font)\s*:\s*([^;{}]+)/g)) {
      const [, property, value] = match;
      const ok =
        property === "font"
          ? allowedShorthand(value)
          : allowedFamily(value) || VISUALIZATION_FONTS.get(rel(file)) === strip(value);
      if (!ok) at(match.index ?? 0, `${property}: ${value.trim()}`);
    }
  } else {
    // CSS that code writes out, in a string.
    for (const match of text.matchAll(/(?<![\w$.-])font-family\s*:\s*([^;{}"'`\n]+)/g)) {
      if (!allowedFamily(match[1])) at(match.index ?? 0, `font-family: ${match[1].trim()}`);
    }
    // A style object's key, quoted or not.
    const keys = /(?<![\w$.-])(?:(["'])(fontFamily|font-family|font)\1|(fontFamily|font))\s*:\s*([^,}\n]+)/g;
    for (const match of text.matchAll(keys)) {
      const key = match[2] ?? match[3];
      const property = key === "font" ? "font" : "fontFamily";
      if (!allowedInCode(property, match[4])) at(match.index ?? 0, `${key}: ${match[4].trim()}`);
    }
    for (const match of text.matchAll(/\.(fontFamily|font)\s*=(?!=)\s*([^;\n]+)/g)) {
      const [, property, value] = match;
      if (!allowedInCode(property, value)) at(match.index ?? 0, `.${property} = ${value.trim()}`);
    }
    for (const match of text.matchAll(/\bsetProperty\(\s*["'](font-family|font)["']\s*,\s*([^)]+)\)/g)) {
      const [, property, value] = match;
      if (!allowedInCode(property === "font" ? "font" : "fontFamily", value)) {
        at(match.index ?? 0, `setProperty("${property}", ${value.trim()})`);
      }
    }
    // An SVG text's own attribute.
    for (const match of text.matchAll(/\bfontFamily=\{?\s*(["'`])([^"'`]*)\1/g)) {
      if (!allowedFamily(match[2])) at(match.index ?? 0, `fontFamily=${match[1]}${match[2]}${match[1]}`);
    }
  }
  return out;
}

describe("the font scanner", () => {
  // Guards on the guard: each shape a font is written in is caught, and what
  // is allowed passes.
  const found = (file: string, source: string) => strays(path.join(SRC, file), source);

  it("allows the two tokens and inherit, and nothing else", () => {
    expect(found("a.module.css", ".a { font-family: var(--curio-font-family); }")).toEqual([]);
    expect(found("a.module.css", ".a { font-family: var(--curio-font-mono) !important; }")).toEqual([]);
    expect(found("a.module.css", ".a { font-family: inherit; }")).toEqual([]);
    expect(found("a.module.css", ".a { font-family: Rubik, sans-serif; }")).toHaveLength(1);
    expect(found("a.module.css", ".a { font-family: monospace; }")).toHaveLength(1);
    // A token with fallbacks of its own repeats the stack the token holds.
    expect(found("a.module.css", ".a { font-family: var(--curio-font-mono, ui-monospace, monospace); }")).toHaveLength(1);
  });

  it("reads a font shorthand's family", () => {
    expect(found("a.module.css", ".a { font: inherit; }")).toEqual([]);
    expect(found("a.module.css", ".a { font: 600 10.5px/17px var(--curio-font-mono); }")).toEqual([]);
    expect(found("a.module.css", ".a { font: italic 12px/1.3 var(--curio-font-family); }")).toEqual([]);
    expect(found("a.module.css", ".a { font: 12px Arial; }")).toHaveLength(1);
    expect(found("a.module.css", ".a { font: 12px Arial, var(--curio-font-family); }")).toHaveLength(1);
  });

  it("leaves the tokens' own declarations and comments alone", () => {
    expect(found("a.css", ":root { --curio-font-family: Rubik, sans-serif; }")).toEqual([]);
    expect(found("a.css", "/* font-family: Arial; */ .a { font: inherit; }")).toEqual([]);
    expect(found("a.tsx", "// fontFamily: \"Arial\"\nconst x = 1;")).toEqual([]);
  });

  it("allows a user's plot its own font in Node.css alone", () => {
    const plot = '[id^="autk-grammar-plot-"] { font-family: system-ui, sans-serif; }';
    expect(found("components/Node.css", plot)).toEqual([]);
    expect(found("components/Other.module.css", plot)).toHaveLength(1);
    expect(found("components/Node.css", ".a { font-family: Arial; }")).toHaveLength(1);
  });

  it("allows @font-face in fonts.css alone", () => {
    const face = "@font-face { font-family: 'Rubik'; src: url('../assets/fonts/rubik-latin.woff2'); }";
    expect(strays(FONTS_CSS, face)).toEqual([]);
    expect(found("components/a.module.css", face)).toHaveLength(2);
  });

  it("reads a style object, a style written onto an element and an SVG attribute", () => {
    expect(found("a.tsx", 'const s = { fontFamily: "var(--curio-font-family)" };')).toEqual([]);
    expect(found("a.tsx", "const s = { fontFamily: 'inherit', font: \"inherit\" };")).toEqual([]);
    expect(found("a.tsx", 'const s = { fontFamily: fontToken("--curio-font-mono") };')).toEqual([]);
    expect(found("a.tsx", 'const s = { fontFamily: "Rubik" };')).toHaveLength(1);
    expect(found("a.tsx", 'const s = { "font-family": "Arial", "fontFamily": "inherit" };')).toHaveLength(1);
    expect(found("a.tsx", 'const s = { fontFamily: \'"Roboto","Helvetica","Arial",sans-serif\' };')).toHaveLength(1);
    expect(found("a.tsx", "const s = { fontFamily: stack };")).toHaveLength(1);
    expect(found("a.ts", 'const config = { font: "Rubik, sans-serif" };')).toHaveLength(1);
    expect(found("a.ts", 'el.style.fontFamily = "Arial";')).toHaveLength(1);
    expect(found("a.ts", 'el.style.setProperty("font-family", "Arial");')).toHaveLength(1);
    expect(found("a.tsx", '<text fontFamily="sans-serif">x</text>')).toHaveLength(1);
    expect(found("a.ts", 'const css = ".a { font-family: Arial; }";')).toHaveLength(1);
  });

  it("does not read a URL in a string as a comment", () => {
    expect(found("a.ts", 'const a = "https://x.org"; const s = { fontFamily: "Arial" };')).toHaveLength(1);
  });
});

describe("every font in Curio's code is one of its two tokens", () => {
  const files = sources();

  it("found the files it is guarding", () => {
    // A guard on the guard: a moved src/ would pass the case below vacuously.
    expect(files.filter((f) => f.endsWith(".css")).length).toBeGreaterThan(100);
    expect(files.filter((f) => f.endsWith(".tsx")).length).toBeGreaterThan(100);
    expect(files).toContain(FONTS_CSS);
  });

  it("names no font of its own", () => {
    const found = files.flatMap((file) => strays(file, fs.readFileSync(file, "utf8")));
    expect(found).toEqual([]);
  });
});

/** The first family of a token's stack in curioTokens.css, unquoted. */
function firstFamilyOf(token: string): string {
  const tokens = fs.readFileSync(TOKENS_CSS, "utf8");
  const value = new RegExp(`${token}:\\s*([^;]+);`).exec(tokens)?.[1] ?? "";
  return value.split(",")[0].trim().replace(/^["']|["']$/g, "");
}

/** The families fonts.css's @font-face rules declare. */
function shippedFamilies(): Set<string> {
  const css = fs.readFileSync(FONTS_CSS, "utf8");
  return new Set(
    [...css.matchAll(/@font-face\s*\{[^}]*font-family:\s*['"]?([^'";]+)['"]?;/g)].map((m) => m[1].trim()),
  );
}

describe("each token names a font Curio ships", () => {
  it("draws words in Rubik and code in Source Code Pro", () => {
    expect(firstFamilyOf("--curio-font-family")).toBe("Rubik");
    expect(firstFamilyOf("--curio-font-mono")).toBe("Source Code Pro");
  });

  it("ships the font each token names first, and no other", () => {
    expect([...shippedFamilies()].sort()).toEqual(
      [firstFamilyOf("--curio-font-family"), firstFamilyOf("--curio-font-mono")].sort(),
    );
  });

  it("keeps each shipped font's license beside its files", () => {
    // Both are under the SIL Open Font License, which asks that every copy
    // carry its notice and the license.
    for (const family of shippedFamilies()) {
      const slug = family.toLowerCase().replace(/\s+/g, "-");
      const license = path.join(FONT_FILES, `${slug}-OFL.txt`);
      expect(fs.existsSync(license)).toBe(true);
      expect(fs.readFileSync(license, "utf8")).toMatch(/SIL OPEN FONT LICENSE Version 1\.1/);
      expect(fs.readdirSync(FONT_FILES).filter((name) => name.startsWith(`${slug}-`) && name.endsWith(".woff2")))
        .not.toEqual([]);
    }
  });
});
