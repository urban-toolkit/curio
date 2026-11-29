import fs from "fs";
import path from "path";

import { declaredValue } from "../_support/cssRules";

/**
 * The chat's quiet lines and the plan card's controls in the type and the
 * colours of the leaner chat's boards (S02 and S02-details): a reply's run
 * details line in the line's own grey, its skills in the text's font and its
 * tools in the code font; the plan card's Details label in #45454F; a row's
 * Solve drawn 22px tall and no harder to hit than main's.
 *
 * Source-read: Jest maps CSS modules to `identity-obj-proxy`, so a rendered
 * assertion cannot see which rules apply. The reconstruction e2e measures the
 * row's Solve in a browser.
 */
const SRC = path.resolve(__dirname, "../..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf8");
const PANEL = read("components/agents/attach/AgentChatPanel.module.css");
const CARD = read("components/agents/content/AgentReviewCard.module.css");
const TOKENS = read("styles/curioTokens.css");
const token = (name: string) => new RegExp(`\\n\\s*${name}:\\s*([^;]+);`).exec(TOKENS)?.[1].trim();

describe("a reply's run details line", () => {
  it("is in the line's own grey, #6B6B76, its skills in the text's font", () => {
    expect(declaredValue(PANEL, ".turnSkills", "color")).toBe("var(--curio-text-secondary)");
    expect(token("--curio-text-secondary")).toBe("#6B6B76");
    expect(declaredValue(PANEL, ".turnSkill", "font-family")).toBeUndefined();
  });

  it("names its tools in the code font", () => {
    // Curio's code token, Source Code Pro (curioTokens.css), no other stack.
    expect(declaredValue(PANEL, ".turnTool", "font-family")).toBe("var(--curio-font-mono)");
  });
});

describe("the plan card", () => {
  it("draws its Details label in #45454F", () => {
    expect(declaredValue(CARD, ".planDetailsToggle", "color")).toBe("var(--curio-text-body)");
    expect(token("--curio-text-body")).toBe("#45454F");
  });

  it("draws a row's Solve 22px tall: 4px above and below a 14px line of 12px type", () => {
    expect(declaredValue(CARD, ".planRowSolve", "padding")).toBe("4px 14px");
    expect(declaredValue(CARD, ".planRowSolve", "font-size")).toBe("12px");
    expect(declaredValue(CARD, ".planRowSolve", "line-height")).toBe("14px");
  });

  it("lets a row's Solve answer a pointer 6px above and 3px below its drawn edges: 31px, no less than main's button", () => {
    expect(declaredValue(CARD, ".planRowSolve", "position")).toBe("relative");
    expect(declaredValue(CARD, ".planRowSolve::after", "content")).toBe('""');
    expect(declaredValue(CARD, ".planRowSolve::after", "position")).toBe("absolute");
    expect(declaredValue(CARD, ".planRowSolve::after", "inset")).toBe("-6px 0 -3px");
  });
});
