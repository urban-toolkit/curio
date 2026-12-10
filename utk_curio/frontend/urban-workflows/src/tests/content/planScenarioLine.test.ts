import { planScenarioLine } from "../../components/agents/content/reviewCard/reviewCardText";

// A plan's scenario on its card: what the entry does, then its nodes.
describe("a plan's scenario on its card", () => {
  it("an entry that names a scenario on the canvas says the nodes it lists join it, a node on the canvas already among them", () => {
    expect(planScenarioLine({ nodes: [{ label: "Proposal height (ft)" }], onCanvas: true })).toBe(
      "on the canvas, these nodes join it · Proposal height (ft)",
    );
  });

  it("a new scenario that joins a set on the canvas names the set", () => {
    expect(
      planScenarioLine({
        nodes: [{ label: "Add other building design" }, { label: "Map: with other buildings" }],
        set: "1550 Bedford Avenue shade",
      }),
    ).toBe("in the set 1550 Bedford Avenue shade · Add other building design, Map: with other buildings");
  });
});
