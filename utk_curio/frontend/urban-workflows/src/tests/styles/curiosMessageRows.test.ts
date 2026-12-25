import fs from "fs";
import path from "path";

/**
 * On one of Curio's dataflows the top of the canvas has three rows under the
 * bar: the message that says how to keep a change, the agents' dock (a hosted
 * guest's), and the dataflow's title. A title is as long as its dataflow's
 * name, so on the message's row it would run under it. The rail of tools, at
 * the left, starts on the title's row, and the title past it.
 *
 * Source-read, as canvasTitleBesideTheDock.test.ts is: jsdom lays nothing out.
 * test_curios_dataflows_e2e.py measures the three and the rail in a browser.
 */
const read = (file: string) => fs.readFileSync(path.resolve(__dirname, "../../components", file), "utf8");
const TOP = read("menus/top/UpMenu.module.css");
const DOCK = read("agents/attach/AgentDock.module.css");
const TOOLS = read("menus/nodes/ToolsMenu.module.css");

const TITLE = ".workflowNameContainer";
/** The title below the message. */
const LOWERED = ".workflowNameContainerBelowMessage";
/** The white band behind the title in the notebook view. */
const BAND = ".workflowNameContainerNotebook::before";

/** The declarations of *selector*'s rule in *css*; none without the rule. */
function rule(css: string, selector: string): Record<string, string> {
  const at = css.indexOf(`\n${selector} {`);
  if (at === -1) return {};
  const body = css.slice(css.indexOf("{", at) + 1, css.indexOf("}", at)).replace(/\/\*[\s\S]*?\*\//g, "");
  return Object.fromEntries(
    body.split(";").map((line) => line.split(/:(.*)/s).map((part) => (part ?? "").trim())).filter(([name]) => name),
  );
}

/** The pixels a value ends with: 48 of `calc(var(--curio-top-bar-height) + 48px)`. */
const px = (value: string | undefined) => Number(/(-?\d+)px\)?$/.exec(value ?? "")?.[1]);

/** The message's style: the shared dataflow's banner, and what it changes. */
const message = () => ({ ...rule(TOP, ".sharedBanner"), ...rule(TOP, ".curiosMessage") }) as Record<string, string>;

/** How far under the bar the message ends: its button, its padding and a border of 1px a side. */
function messageBottom(): number {
  const [above, , below] = message().padding.split(" ").map((side) => parseInt(side, 10));
  return px(message().top) + above + px(rule(TOP, ".curiosMessageButton")["min-height"]) + below + 2;
}

/** The height of an agent's chip in the dock (AgentAvatarBadge.module.css). */
const CHIP = 32;

test("the message, the dock and the title are a row each", () => {
  const dock = px(rule(DOCK, ".dockBelowMessage").top);
  expect(messageBottom()).toBe(50);
  expect(dock).toBeGreaterThan(messageBottom());
  expect(px(rule(TOP, LOWERED)["margin-top"])).toBeGreaterThan(dock + CHIP);
});

test("the title starts past the rail of tools, which starts on its row, and in the notebook view, which has none, where it was", () => {
  const railEnds = px(rule(TOOLS, ".paletteDock").left) + px(rule(TOOLS, ".builtinStack")["min-width"]);
  const left = px(rule(TOP, LOWERED).left);
  expect(railEnds).toBe(162);
  expect(left).toBeGreaterThan(railEnds);
  expect(rule(TOP, `${LOWERED} .workflowNameStyle`)["max-width"]).toContain(`100vw - ${left}px`);
  expect(rule(TOP, `${LOWERED}.workflowNameContainerNotebook`).left).toBe(rule(TOP, TITLE).left);
});

test("the notebook view's white band starts at the bar wherever the title is, so no cell shows above it", () => {
  const offset = (title: string) => px(rule(TOP, title)["margin-top"]);
  expect(offset(LOWERED)).toBeGreaterThan(offset(TITLE));
  expect(px(rule(TOP, BAND).top)).toBe(-offset(TITLE));
  expect(px(rule(TOP, `${LOWERED}${BAND}`).top)).toBe(-offset(LOWERED));
});

test("the bar's menus open over the message, which is over the title and the dock", () => {
  const level = (style: Record<string, string>) => Number(style["z-index"]);
  expect(level(message())).toBeLessThan(level(rule(TOP, ".canvasHeader")));
  expect(level(message())).toBeGreaterThan(level(rule(TOP, TITLE)));
  expect(level(message())).toBeGreaterThan(level(rule(DOCK, ".dock")));
});
