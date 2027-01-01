/**
 * No built-in template declares `containerStyle.noContent: true`
 * (`spatial-join` left the set in #262, when it gained a body, and Merge Flow
 * was removed); a package template still can. Such a node is always minimized
 * and can never be opened: its chip is all it has, and the menu on it the only
 * control that removes it, drawn and pressed in `nodeHeaderAndMenu.test.tsx`.
 */
import fs from "fs";
import path from "path";

const BUILTIN_MANIFEST = path.resolve(
  __dirname, "../../../../../../packages/curio.builtin@1/manifest.json",
);

describe("noContent nodes", () => {
  it("are no built-in template, so only a package template reaches this control", () => {
    const manifest = JSON.parse(fs.readFileSync(BUILTIN_MANIFEST, "utf8"));
    const noContent = manifest.templates
      .filter((t: any) => t?.containerStyle?.noContent)
      .map((t: any) => t.id)
      .sort();
    // A built-in one arriving should send someone back to this test, not
    // silently inherit a control nobody checked against it.
    expect(noContent).toEqual([]);
  });
});
