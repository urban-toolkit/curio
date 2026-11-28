import fs from "fs";
import path from "path";

/**
 * One font for words and one for code, across Curio (the owner, 11-28: "is
 * everything in Curio using Rubik or something else? This should be
 * standardized").
 *
 * Every font a stylesheet, a style in code, the page or a chart's spec names
 * is one of the two tokens of curioTokens.css, `var(--curio-font-family)` for
 * words (Rubik) and `var(--curio-font-mono)` for code (Source Code Pro), or
 * `inherit`, the parent's. A `font` shorthand gives its sizes and weights, then
 * one token. A family is named only in the tokens and in fonts.css's
 * @font-face rules: the fonts Curio ships. A font variable is set only in
 * curioTokens.css, the tokens, and in base.css, which hands the tokens to
 * Bootstrap and Monaco. In code, a font handed to something that cannot read a
 * CSS variable, as Monaco measures its glyphs in elements of its own and a
 * Vega chart draws on a canvas, is read from a token with `fontToken`.
 *
 * A user's chart keeps the system font it drew in (`VISUALIZATION_FONTS`).
 * Fonts Material UI picks for itself are out of a stylesheet's reach: each of
 * Curio's themes makes them inherit, and the e2e test of rendered fonts
 * (test_one_font_e2e.py) reads them on the page.
 */

const SRC = path.resolve(__dirname, "../..");
const FONTS_CSS = path.join(SRC, "styles", "fonts.css");
const TOKENS_CSS = path.join(SRC, "styles", "curioTokens.css");
const BASE_CSS = path.join(SRC, "styles", "base.css");
const INDEX_HTML = path.join(SRC, "index.html");
const FONT_FILES = path.join(SRC, "assets", "fonts");

const TOKENS = new Set(["var(--curio-font-family)", "var(--curio-font-mono)"]);
const TOKEN_NAMES = new Set(["--curio-font-family", "--curio-font-mono"]);
const SKIP_DIRS = new Set(["node_modules", "dist", "assets", "tests"]);

/**
 * A user's chart keeps the system font it drew in, as its text is the user's,
 * not Curio's. A Vega-Lite chart's own text names sans-serif and an Autark
 * map's controls system-ui, which need no rule here. Two parts of a chart name
 * no font and took the page's, which is Curio's now: an Autark plot's axis
 * titles, and the inputs a Vega-Lite chart binds to its parameters. Each is
 * given the system font by one rule, which the guard allows by its file, its
 * selector and its value exactly, with no `!important`.
 */
export const VISUALIZATION_FONTS = [
  { file: "components/Node.css", selector: '[id^="autk-grammar-plot-"]', value: "system-ui, sans-serif" },
  { file: "components/Node.css", selector: ".vega-bindings", value: "system-ui, sans-serif" },
];

/** The files the guard reads: stylesheets, code, the page and JSON specs. */
function sources(dir: string = SRC, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name)) sources(full, out);
    } else if (/\.(css|tsx?|html|json)$/.test(entry.name) && !entry.name.endsWith(".d.ts")) {
      out.push(full);
    }
  }
  return out;
}

const rel = (file: string) => path.relative(SRC, file).split(path.sep).join("/");

type Kind = "css" | "html" | "json" | "code";

const kindOf = (file: string): Kind =>
  file.endsWith(".css") ? "css" : file.endsWith(".html") ? "html" : file.endsWith(".json") ? "json" : "code";

/** *source* with its comments blanked, its lines kept where they were. */
export function withoutComments(source: string, kind: Kind): string {
  const blank = (text: string) => text.replace(/[^\n]/g, " ");
  if (kind === "css") return source.replace(/\/\*[\s\S]*?\*\//g, blank);
  if (kind === "html") return source.replace(/<!--[\s\S]*?-->|\/\*[\s\S]*?\*\//g, blank);
  if (kind === "json") return source;
  // In code, a block comment opens where code can stop (not the `/*` of
  // `image/*` or a glob in a string), and a line comment is not the `//` of a
  // URL or of a word in a string.
  return source
    .replace(/(^|[\s({[,;=>!&|?:])(\/\*[\s\S]*?\*\/)/g, (_match, lead: string, comment: string) => lead + blank(comment))
    .replace(/(^|[^:\\"'`\w])(\/\/[^\n]*)/gm, (_match, lead: string, comment: string) => lead + blank(comment));
}

const lineOf = (text: string, index: number) => text.slice(0, index).split("\n").length;

const strip = (value: string) => value.replace(/\s*!important\s*$/, "").trim();

/** The selector of the CSS rule that holds the declaration at *index*. */
export function selectorAt(css: string, index: number): string {
  let depth = 0;
  for (let i = index - 1; i >= 0; i -= 1) {
    if (css[i] === "}") depth += 1;
    else if (css[i] === "{") {
      if (depth === 0) {
        let start = i - 1;
        while (start >= 0 && !"{};".includes(css[start])) start -= 1;
        return css.slice(start + 1, i).trim().replace(/\s+/g, " ");
      }
      depth -= 1;
    }
  }
  return "";
}

/**
 * The code from *start* to the first of *stops* outside its brackets and
 * strings: a call's argument, or the expression of a JSX attribute.
 */
function readUntil(text: string, start: number, stops: string): string {
  let depth = 0;
  let quote = "";
  for (let i = start; i < text.length; i += 1) {
    const c = text[i];
    if (quote) {
      if (c === "\\") i += 1;
      else if (c === quote) quote = "";
    } else if (c === '"' || c === "'" || c === "`") {
      quote = c;
    } else if (depth === 0 && stops.includes(c)) {
      return text.slice(start, i).trim();
    } else if ("([{".includes(c)) {
      depth += 1;
    } else if (")]}".includes(c)) {
      depth -= 1;
    }
  }
  return text.slice(start).trim();
}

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

/** A custom property that holds a font: its name says font, and not a size or a weight. */
const isFontVariable = (name: string) => /^--[\w-]*font[\w-]*$/i.test(name) && !/size|weight/i.test(name);

/** Where a font variable may be set, and to what: the tokens in curioTokens.css, and the tokens alone in base.css. */
function variableProblem(file: string, name: string, value: string): string | null {
  if (file === TOKENS_CSS) return TOKEN_NAMES.has(name) ? null : "a font variable other than Curio's two tokens";
  if (file === BASE_CSS) return TOKENS.has(value.trim()) ? null : "base.css hands on a token and nothing else";
  return "a font variable is set in curioTokens.css and base.css alone";
}

/** A user's chart's text kept in the system font, by its one rule. */
const pinned = (file: string, selector: string, value: string) =>
  VISUALIZATION_FONTS.some((pin) => rel(file) === pin.file && selector === pin.selector && value.trim() === pin.value);

/** Every font *file* names that Curio does not allow, as `file:line: what`. */
export function strays(file: string, source: string): string[] {
  const kind = kindOf(file);
  let text = withoutComments(source, kind);
  const out: string[] = [];
  const at = (index: number, what: string) => out.push(`${rel(file)}:${lineOf(text, index)}: ${what}`);
  if (file === FONTS_CSS) {
    // The fonts Curio ships: the one place a family is declared.
    text = text.replace(/@font-face\s*\{[^}]*\}/g, (block) => block.replace(/[^\n]/g, " "));
  }
  for (const match of text.matchAll(/@font-face/g)) {
    at(match.index ?? 0, "@font-face outside styles/fonts.css");
  }
  if (kind === "css" || kind === "html") {
    // On the page, a style element's or attribute's CSS, which a quote or a tag ends.
    const value = kind === "html" ? "[^;{}\"'<>]+" : "[^;{}]+";
    const declarations = new RegExp(`(?<![\\w-])(font-family|font|--[\\w-]+)\\s*:\\s*(${value})`, "g");
    for (const match of text.matchAll(declarations)) {
      const [, property, given] = match;
      const index = match.index ?? 0;
      if (property.startsWith("--")) {
        const problem = isFontVariable(property) ? variableProblem(file, property, given) : null;
        if (problem) at(index, `${property}: ${given.trim()} (${problem})`);
        continue;
      }
      const ok =
        property === "font"
          ? allowedShorthand(given)
          : allowedFamily(given) || pinned(file, selectorAt(text, index), given);
      if (!ok) at(index, `${property}: ${given.trim()}`);
    }
  } else if (kind === "json") {
    // A chart's spec: a font key that holds a string. A schema's font keys hold objects.
    for (const match of text.matchAll(/"([\w-]*font|font-family|fontFamily)"\s*:\s*("[^"]*")/gi)) {
      const [, key, value] = match;
      if (!allowedInCode(/^font$/i.test(key) ? "font" : "fontFamily", value)) at(match.index ?? 0, `"${key}": ${value}`);
    }
  } else {
    // CSS that code writes out, in a string.
    for (const match of text.matchAll(/(?<![\w$.-])(font-family|--[\w-]+)\s*:\s*([^;{}"'`\n]+)/g)) {
      const [, property, value] = match;
      if (property.startsWith("--")) {
        if (isFontVariable(property)) at(match.index ?? 0, `${property}: ${value.trim()} (${variableProblem(file, property, value)})`);
      } else if (!allowedFamily(value)) {
        at(match.index ?? 0, `font-family: ${value.trim()}`);
      }
    }
    // A style object's key, quoted or not, or a chart config's: `fontFamily`,
    // `font`, and any key that ends in font, as Vega's `labelFont` and `titleFont`.
    const keys = /(?<![\w$.-])(?:(["'`])((?!--)[\w-]*font|font-family|fontFamily)\1|([\w$]*font|fontFamily))\s*:\s*([^,}\n]+)/gi;
    for (const match of text.matchAll(keys)) {
      const key = match[2] ?? match[3];
      if (!allowedInCode(/^font$/i.test(key) ? "font" : "fontFamily", match[4])) {
        at(match.index ?? 0, `${key}: ${match[4].trim()}`);
      }
    }
    // A style object's font variable, its key quoted or computed.
    for (const match of text.matchAll(/(?<![\w$.-])\[?\s*(["'`])(--[\w-]+)\1\s*\]?\s*:\s*([^,}\n]+)/g)) {
      if (isFontVariable(match[2])) {
        at(match.index ?? 0, `"${match[2]}": ${match[3].trim()} (${variableProblem(file, match[2], match[3])})`);
      }
    }
    // A style written onto an element, by its property or by index.
    const written = /(?:\.(fontFamily|font)|\[\s*(["'`])(fontFamily|font-family|font)\2\s*\])\s*=(?!=)\s*([^;\n]+)/g;
    for (const match of text.matchAll(written)) {
      const key = match[1] ?? match[3];
      if (!allowedInCode(key === "font" ? "font" : "fontFamily", match[4])) {
        at(match.index ?? 0, `${key} = ${match[4].trim()}`);
      }
    }
    // A font set through a call: d3's `.attr()` and `.style()`, the DOM's
    // `setAttribute()` and a style's `setProperty()`.
    for (const match of text.matchAll(/\b(attr|style|setAttribute|setProperty)\(\s*(["'`])([\w-]+)\2\s*,/g)) {
      const [, call, , name] = match;
      const value = readUntil(text, (match.index ?? 0) + match[0].length, ",)");
      if (name === "font-family" || name === "font") {
        if (!allowedInCode(name === "font" ? "font" : "fontFamily", value)) at(match.index ?? 0, `${call}("${name}", ${value})`);
      } else if (isFontVariable(name)) {
        at(match.index ?? 0, `${call}("${name}", ${value}) (${variableProblem(file, name, value)})`);
      }
    }
    // An SVG text's own attribute, or a component's: `fontFamily="..."` or `fontFamily={...}`.
    for (const match of text.matchAll(/\bfontFamily=(?:(["'])([^"']*)\1|\{)/g)) {
      const value = match[1] ? `${match[1]}${match[2]}${match[1]}` : readUntil(text, (match.index ?? 0) + match[0].length, "}");
      if (!allowedInCode("fontFamily", value)) at(match.index ?? 0, `fontFamily=${match[1] ? value : `{${value}}`}`);
    }
    // A Material UI theme names its own font, Roboto, unless it is told one.
    for (const match of text.matchAll(/\bcreateTheme\(/g)) {
      const options = readUntil(text, (match.index ?? 0) + match[0].length, ")");
      const typography = /\btypography\s*:\s*\{/.exec(options);
      const fields = typography ? readUntil(options, typography.index + typography[0].length, "}") : "";
      const font = /\bfontFamily\s*:\s*([^,}\n]+)/.exec(fields);
      if (!font || !allowedInCode("fontFamily", font[1])) {
        at(match.index ?? 0, "createTheme() sets no typography.fontFamily of inherit or a token, so Material UI draws in Roboto");
      }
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

  it("leaves comments alone", () => {
    expect(found("a.css", "/* font-family: Arial; */ .a { font: inherit; }")).toEqual([]);
    expect(found("a.tsx", "// fontFamily: \"Arial\"\nconst x = 1;")).toEqual([]);
  });

  it("allows a font variable to be set in the tokens and in base.css alone", () => {
    expect(strays(TOKENS_CSS, ":root { --curio-font-family: Rubik, sans-serif; --curio-font-size-sm: 12px; }")).toEqual([]);
    expect(strays(TOKENS_CSS, ":root { --curio-font-code: Menlo, monospace; }")).toHaveLength(1);
    expect(strays(BASE_CSS, "html:root { --bs-font-monospace: var(--curio-font-mono); }")).toEqual([]);
    expect(strays(BASE_CSS, "html .monaco-editor { --monaco-monospace-font: var(--curio-font-mono); }")).toEqual([]);
    expect(strays(BASE_CSS, "html:root { --bs-font-monospace: Menlo, monospace; }")).toHaveLength(1);
    expect(found("a.css", ":root { --curio-font-family: Rubik, sans-serif; }")).toHaveLength(1);
    expect(found("a.module.css", ".panel { --curio-font-mono: Menlo }")).toHaveLength(1);
    expect(found("a.module.css", ".panel { --curio-font-family: var(--curio-font-mono); }")).toHaveLength(1);
    expect(found("a.module.css", ".panel { --panel-font-size: 12px; --heading-font-weight: 600; }")).toEqual([]);
    expect(found("a.tsx", 'const s = { "--curio-font-mono": "Menlo" };')).toHaveLength(1);
    expect(found("a.tsx", 'const s = { ["--panel-font"]: stack };')).toHaveLength(1);
    expect(found("a.ts", 'el.style.setProperty("--curio-font-family", "Arial");')).toHaveLength(1);
    expect(found("a.ts", 'const css = ":root { --curio-font-mono: Menlo }";')).toHaveLength(1);
    expect(found("a.ts", 'el.style.setProperty("--panel-font-size", "12px");')).toEqual([]);
  });

  it("allows a user's chart the system font by its one rule alone", () => {
    const plot = '[id^="autk-grammar-plot-"] { font-family: system-ui, sans-serif; }';
    const bindings = ".vega-bindings { font-family: system-ui, sans-serif; }";
    expect(found("components/Node.css", `${plot}\n${bindings}`)).toEqual([]);
    expect(found("components/Other.module.css", plot)).toHaveLength(1);
    expect(found("components/Other.module.css", bindings)).toHaveLength(1);
    expect(found("components/Node.css", ".vega-bindings label { font-family: system-ui, sans-serif; }")).toHaveLength(1);
    expect(found("components/Node.css", '[id^="autk-grammar-plot-"], .a { font-family: system-ui, sans-serif; }')).toHaveLength(1);
    expect(found("components/Node.css", ".vega-bindings { font-family: system-ui, sans-serif !important; }")).toHaveLength(1);
    expect(found("components/Node.css", ".vega-bindings { font-family: Arial, sans-serif; }")).toHaveLength(1);
    expect(found("components/Node.css", ".vega-bindings { font: 12px system-ui, sans-serif; }")).toHaveLength(1);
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

  it("reads a font given in JSX, by d3, by a call, by index and in a chart's config", () => {
    expect(found("a.tsx", "<text fontFamily={stack}>x</text>")).toHaveLength(1);
    expect(found("a.tsx", '<text fontFamily={"var(--curio-font-family)"}>x</text>')).toEqual([]);
    expect(found("a.tsx", '<text fontFamily={fontToken("--curio-font-family")}>x</text>')).toEqual([]);
    expect(found("a.ts", 'svg.append("text").attr("font-family", "sans-serif");')).toHaveLength(1);
    expect(found("a.ts", 'label.style("font", "12px Arial");')).toHaveLength(1);
    expect(found("a.ts", 'label.style("font-family", fontToken("--curio-font-family"));')).toEqual([]);
    expect(found("a.ts", 'node.setAttribute("font-family", family);')).toHaveLength(1);
    expect(found("a.ts", 'el.style.setProperty("font-family", fontToken("--curio-font-mono"));')).toEqual([]);
    expect(found("a.ts", 'el.style["fontFamily"] = "Arial";')).toHaveLength(1);
    expect(found("a.ts", "el.style['font-family'] = 'inherit';")).toEqual([]);
    expect(found("a.ts", 'const c = { axis: { labelFont: "Rubik", titleFont: fontToken("--curio-font-family") } };')).toHaveLength(1);
    expect(found("a.ts", 'const c = { legend: { "LabelFONT": "Arial" } };')).toHaveLength(1);
    expect(found("a.ts", "const c = { fontSize: 12, fontWeight: 600, fontStyle: 'italic' };")).toEqual([]);
  });

  it("reads the page and a chart's JSON spec", () => {
    expect(found("index.html", "<style>body { font-family: Arial; }</style>")).toHaveLength(1);
    expect(found("index.html", '<div style="font-family: var(--curio-font-family)">x</div>')).toEqual([]);
    expect(found("index.html", '<div style="font: 12px Arial">x</div>')).toHaveLength(1);
    expect(found("index.html", '<div style="--curio-font-family: Arial">x</div>')).toHaveLength(1);
    expect(found("index.html", "<!-- font-family: Arial; --><div></div>")).toEqual([]);
    expect(found("specs/chart.json", '{ "config": { "font": "Rubik", "axis": { "labelFont": "Arial" } } }')).toHaveLength(2);
    expect(found("specs/schema.json", '{ "properties": { "font": { "type": "string" }, "fontSize": 12 } }')).toEqual([]);
  });

  it("asks every Material UI theme for an inherited font or a token", () => {
    expect(found("a.ts", 'createTheme({ typography: { fontFamily: "inherit" } });')).toEqual([]);
    expect(found("a.ts", 'createTheme({ typography: { fontSize: 12, fontFamily: fontToken("--curio-font-family") } });')).toEqual([]);
    expect(found("a.ts", "createTheme({ palette: { primary: { main: '#fff' } } });")).toHaveLength(1);
    expect(found("a.ts", "createTheme({ typography: { fontSize: 12 } });")).toHaveLength(1);
    expect(found("a.ts", "createTheme();")).toHaveLength(1);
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
    expect(files.filter((f) => f.endsWith(".json")).length).toBeGreaterThan(10);
    expect(files).toContain(FONTS_CSS);
    expect(files).toContain(BASE_CSS);
    expect(files).toContain(INDEX_HTML);
  });

  it("names no font of its own", () => {
    const found = files.flatMap((file) => strays(file, fs.readFileSync(file, "utf8")));
    expect(found).toEqual([]);
  });
});

describe("a user's chart keeps the system font it drew in", () => {
  it("gives each part of a chart that names no font of its own the system font", () => {
    for (const pin of VISUALIZATION_FONTS) {
      const css = withoutComments(fs.readFileSync(path.join(SRC, pin.file), "utf8"), "css");
      const families = [...css.matchAll(/(?<![\w-])font-family\s*:\s*([^;{}]+)/g)]
        .filter((match) => selectorAt(css, match.index ?? 0) === pin.selector)
        .map((match) => match[1].trim());
      expect({ selector: pin.selector, families }).toEqual({ selector: pin.selector, families: [pin.value] });
    }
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
