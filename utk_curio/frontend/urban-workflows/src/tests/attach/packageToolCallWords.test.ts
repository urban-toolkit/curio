/**
 * A failed call of a package's tool reads by the tool's own name.
 *
 * Curio's tools each have words for their call in the chat; a package's tool
 * has the name its manifest gives it, which the call's record and its event
 * carry.
 */
import { failedCallWords } from "../../components/agents/attach/chat/chatPanelDerived";
import { toolCallOf } from "../../providers/agents/turnAsks";

const EVENT = {
  tool: "test.networks/check", status: "refused", reason: "The map draws no lines.", label: "Check a network of lines",
};

it("names the tool as people do, then why it failed", () => {
  const call = toolCallOf(EVENT);
  expect(call).toEqual(EVENT);
  expect(failedCallWords(call)).toBe("Check a network of lines failed: The map draws no lines.");
});

it("keeps Curio's words for Curio's own tools, and says a step for a tool with neither", () => {
  expect(failedCallWords({ tool: "network.check", status: "refused", reason: "no lines" }))
    .toBe("Checking a network of lines failed: no lines");
  const plain = toolCallOf({ tool: "node.read", status: "error", reason: "no node" });
  expect(plain).not.toHaveProperty("label");
  expect(failedCallWords(plain)).toBe("A step failed: no node");
});
