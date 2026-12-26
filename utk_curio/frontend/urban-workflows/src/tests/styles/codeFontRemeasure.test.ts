import * as fs from "fs";
import * as path from "path";
import { firstFamily, fontToken, loadTheCodeFont, remeasureWhenTheCodeFontLoads } from "../../styles/fontTokens";

/**
 * Monaco measures its glyphs when an editor starts and keeps the widths. An
 * editor started before Source Code Pro loaded keeps a fallback's widths, so
 * its caret and selections drift from the text once the font draws. Every page
 * starts loading the code font as it opens, with an editor or without, and
 * Monaco, once it is there, measures again each time a face of it lands. The
 * e2e side, an editor started on a wider stand-in, is test_one_font_e2e.py.
 */

const CODE_STACK = '"Source Code Pro", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Courier New", monospace';

class FakeFonts extends EventTarget {
  readonly loads: string[] = [];

  load(font: string): Promise<FontFace[]> {
    this.loads.push(font);
    return Promise.resolve([]);
  }
}

/** A FontFaceSet's `loadingdone`, with the families of the faces that loaded. */
function landed(fonts: FakeFonts, ...families: string[]): void {
  const event = new Event("loadingdone") as Event & { fontfaces: { family: string }[] };
  event.fontfaces = families.map((family) => ({ family }));
  fonts.dispatchEvent(event);
}

function watched(): { fonts: FakeFonts; remeasure: jest.Mock } {
  const fonts = new FakeFonts();
  const remeasure = jest.fn();
  remeasureWhenTheCodeFontLoads(remeasure, fonts as unknown as FontFaceSet, CODE_STACK);
  return { fonts, remeasure };
}

describe("every page starts loading Curio's code font", () => {
  it("at the weights code uses", () => {
    const fonts = new FakeFonts();
    loadTheCodeFont(fonts as unknown as FontFaceSet, CODE_STACK);
    expect(fonts.loads).toEqual(['400 13px "Source Code Pro"', '600 13px "Source Code Pro"']);
  });

  it("before it draws anything: the entry point asks for it, not the code editor, which loads later or never", () => {
    const entry = fs.readFileSync(path.join(__dirname, "../../index.tsx"), "utf8");
    expect(entry).toMatch(/^loadTheCodeFont\(\);$/m);
    expect(entry.indexOf("loadTheCodeFont();")).toBeLessThan(entry.indexOf("ReactDOM.createRoot("));
  });

  it("does nothing where the page has no font set", () => {
    expect(() => loadTheCodeFont(undefined, CODE_STACK)).not.toThrow();
  });
});

describe("a code editor measures Curio's code font once it lands", () => {

  it("measures again when a face of the code font lands", () => {
    const { fonts, remeasure } = watched();
    expect(remeasure).not.toHaveBeenCalled();
    landed(fonts, "Source Code Pro");
    expect(remeasure).toHaveBeenCalledTimes(1);
  });

  it("measures again for each later face of it, another weight or subset", () => {
    const { fonts, remeasure } = watched();
    landed(fonts, "Source Code Pro");
    landed(fonts, '"Source Code Pro"', "Rubik");
    expect(remeasure).toHaveBeenCalledTimes(2);
  });

  it("leaves the editors alone when only another font lands", () => {
    const { fonts, remeasure } = watched();
    landed(fonts, "Rubik");
    landed(fonts, "ui-monospace");
    landed(fonts);
    expect(remeasure).not.toHaveBeenCalled();
  });

  it("does nothing where the page has no font set", () => {
    expect(() => remeasureWhenTheCodeFontLoads(jest.fn(), undefined, CODE_STACK)).not.toThrow();
  });
});

describe("a font token read in code", () => {
  it("names the first family of a stack, unquoted", () => {
    expect(firstFamily(CODE_STACK)).toBe("Source Code Pro");
    expect(firstFamily("Rubik, -apple-system, sans-serif")).toBe("Rubik");
    expect(firstFamily("  'Source Code Pro' , monospace")).toBe("Source Code Pro");
  });

  it("is the variable itself where no stylesheet holds the token", () => {
    // Jest loads no stylesheet, so nothing defines the tokens on the page.
    expect(fontToken("--curio-font-mono")).toBe("var(--curio-font-mono)");
    expect(fontToken("--curio-font-family")).toBe("var(--curio-font-family)");
  });
});
