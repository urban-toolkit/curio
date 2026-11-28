import fs from "fs";
import path from "path";

/**
 * The builder strip's buttons keep their labels on one line (#505).
 *
 * `.actions` was a flex row with no wrapping and the buttons could shrink, so a
 * full row squeezed "Solve this node" and "Build & validate plan" down to
 * their longest word and broke the labels over two or three lines.
 *
 * Source-read, as in bundlePreviewScroll.test.ts: jest maps CSS modules to
 * `identity-obj-proxy`, so a rendered assertion cannot see which rules apply.
 */
const CSS = fs.readFileSync(
  path.resolve(__dirname, "../../components/agents/attach/AgentBuilderStrip.module.css"),
  "utf8",
);

function ruleBody(selector: string): string | null {
  const at = CSS.indexOf("\n" + selector + " {");
  if (at === -1) return null;
  const open = CSS.indexOf("{", at);
  return CSS.slice(open + 1, CSS.indexOf("}", open));
}

describe("builder strip button rows", () => {
  test("a full row wraps its buttons to a new line", () => {
    expect(ruleBody(".actions")).toMatch(/flex-wrap:\s*wrap;/);
  });

  test("a button neither shrinks nor wraps its label", () => {
    const body = ruleBody(".solve,\n.run");
    expect(body).toMatch(/white-space:\s*nowrap;/);
    expect(body).toMatch(/flex-shrink:\s*0;/);
  });

  test("a hint beside a button is what wraps", () => {
    const body = ruleBody(".actions > .hint");
    expect(body).toMatch(/flex:\s*1 1 0;/);
    expect(body).toMatch(/min-width:\s*0;/);
  });
});

describe("the plan line", () => {
  test("its words give way before its action and its menu, wrapping between words, and cut none (step 5.1)", () => {
    const words = ruleBody(".lineWords");
    expect(words).toMatch(/\n\s*flex:\s*1;/);
    expect(words).toContain("min-width: 0;");
    // "Paused · Load pedestrians needs a sou…" cut a word: the words wrap
    // onto another line instead, and only a word wider than the line breaks.
    for (const cut of [/overflow:\s*hidden/, /text-overflow:\s*ellipsis/, /white-space:\s*nowrap/]) {
      expect(words).not.toMatch(cut);
    }
    expect(words).toContain("overflow-wrap: break-word;");
    // The line grows to hold them.
    expect(ruleBody(".line")).toMatch(/\n\s*min-height:\s*44px;/);
    expect(ruleBody(".line")).not.toMatch(/\n\s*height:/);
    expect(ruleBody(".moreToggle")).toMatch(/\n\s*flex:\s*none;/);
    expect(ruleBody(".menuWrap")).toMatch(/\n\s*flex:\s*none;/);
  });

  test("its menu opens over the conversation, which never gives it room, and the line keeps its own height", () => {
    expect(ruleBody(".menuWrap")).toMatch(/position:\s*relative;/);
    expect(ruleBody(".menu")).toMatch(/position:\s*absolute;/);
    expect(ruleBody(".plan")).toMatch(/\n\s*flex:\s*none;/);
  });

  test("Solve this node's outcome takes what its button leaves, at most two lines", () => {
    const status = ruleBody(".solveStatus");
    expect(status).toMatch(/flex:\s*1 1 0;/);
    expect(status).toMatch(/min-width:\s*0;/);
    expect(status).toMatch(/-webkit-line-clamp:\s*2;/);
  });
});
