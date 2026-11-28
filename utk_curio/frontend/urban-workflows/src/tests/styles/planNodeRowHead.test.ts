import fs from "fs";
import path from "path";

import { declaredValue } from "../_support/cssRules";

/**
 * The head of a landed plan's node row, in the plan card of the Dataflow
 * Builder's chat (PlanNodeRow), as its stylesheet draws it: the row's Solve
 * and Run, and its state's word ("Needs a source", "Failed", "Building…",
 * "after CPL branches"), keep their words whole on one line and never shrink;
 * the row's name gives way, wrapping between its words, and shows whole
 * (board S02). With the agents rail beside the transcript, the
 * reconstruction's plan card wrapped a row's title, its chip, and its Solve
 * into "Solv" and "e"; then, cut short with an ellipsis, its rows read
 * "Visualise visualizati…" twice, with no way to read either name whole.
 *
 * Source-read: Jest maps CSS modules to `identity-obj-proxy`, so a rendered
 * assertion cannot see which rules apply.
 */
const COMPONENTS = path.resolve(__dirname, "../../components/agents/content");
const CARD = fs.readFileSync(path.join(COMPONENTS, "AgentReviewCard.module.css"), "utf8");
const ROW = fs.readFileSync(path.join(COMPONENTS, "reviewCard/PlanNodeRow.tsx"), "utf8");
const value = (selector: string, property: string) => declaredValue(CARD, selector, property);

describe("a plan row's head", () => {
  test("its Solve, its Run and its state's word keep their words whole, on one line, and never shrink", () => {
    for (const selector of [
      ".planNodeHead > .apply",
      ".planNodeHead > .planRowRun",
      ".planNodeHead > .planRowFailed",
      ".planNodeHead > .planRowWaits",
      ".planNodeHead > .planRowWaitsLink",
      ".planNodeHead > .planRowBuilding",
      ".planNodeHead > .planRowAfter",
    ]) {
      expect([selector, value(selector, "flex")]).toEqual([selector, "none"]);
      expect([selector, value(selector, "white-space")]).toEqual([selector, "nowrap"]);
    }
  });

  test("a built row's tick, beside the name, never shrinks", () => {
    expect(value(".planNodeTick", "flex")).toBe("none");
  });

  test("its name gives way, wrapping between its words, and shows whole, as a link or as plain text", () => {
    for (const selector of [".planNodeTitle", ".planNodeName"]) {
      expect([selector, value(selector, "flex")]).toEqual([selector, "0 1 auto"]);
      // Never held to one line, clipped or cut short.
      expect([selector, value(selector, "white-space")]).toEqual([selector, undefined]);
      expect([selector, value(selector, "overflow")]).toEqual([selector, undefined]);
      expect([selector, value(selector, "text-overflow")]).toEqual([selector, undefined]);
      // Never narrower than its longest word, which a long "after" beside it
      // would otherwise break inside: no min-width of 0, no break inside a
      // word.
      expect([selector, value(selector, "min-width")]).toEqual([selector, undefined]);
      expect([selector, value(selector, "overflow-wrap")]).toEqual([selector, undefined]);
      expect([selector, value(selector, "word-break")]).toEqual([selector, undefined]);
    }
  });

  test("every class the row names is drawn by a rule of its own", () => {
    // identity-obj-proxy answers any name here, while in the app a class the
    // stylesheet lacks is undefined: the row's Run had no rule, and drew as
    // the browser's own button beside the card's Solve. A class named only
    // inside another selector (`.planNodeHead > .run`) is defined, yet draws
    // nothing of its own, so it does not count.
    const named = [...new Set([...ROW.matchAll(/\bstyles\.([A-Za-z_]\w*)/g)].map((m) => m[1]))];
    expect(named).toEqual(expect.arrayContaining(["planNodeHead", "apply", "planRowRun"]));
    const selectors = [...CARD.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{[^{}]*\}/g)].flatMap((rule) =>
      rule[1].split(",").map((selector) => selector.trim()),
    );
    const ownRule = (name: string) =>
      selectors.some((selector) => selector === `.${name}` || selector.startsWith(`.${name}:`));
    expect(named.filter((name) => !ownRule(name))).toEqual([]);
  });
});
