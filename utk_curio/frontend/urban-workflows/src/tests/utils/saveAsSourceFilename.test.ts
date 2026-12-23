/**
 * Two canvas nodes saved into one package must not share a source file.
 *
 * Every kind is written to `sources/<sourceFilename>` (`toApiPayload`), so a
 * constant fallback meant the second Save-As over a package overwrote the first
 * kind's code. The manifest kept both kinds, which hid it until you ran them:
 * the palette showed two rows executing identical code.
 *
 * This pins what keeps them apart:
 *
 *  - `descriptorToTemplateDraft` derives the filename from the template id,
 *    which already carries the suffix that keeps two same-typed nodes apart,
 *    and takes the file a template came with only for a copy of its id;
 *  - `applyCanvasTemplateConfigToTemplateDraft` reads no filename and no code
 *    from the config the Node settings modal stores on the node, which the
 *    canvas path always merges: it holds those of the time the modal opened;
 *  - `buildTemplateInstallDraft` checks the filename against those of the
 *    package's other templates.
 *
 * The e2e counterpart is
 * `test_package_roundtrip_e2e.py::test_two_kinds_saved_into_one_package_keep_their_own_code`,
 * which proves it through the real archive; this proves it deterministically and
 * in milliseconds.
 */
import {
  applyCanvasTemplateConfigToTemplateDraft,
  canvasTemplateConfigFromDescriptor,
} from "../../utils/canvasTemplateConfig";
import { descriptorToTemplateDraft } from "../../utils/palettePackageFactoryDraft";

const descriptor = (overrides: Record<string, any> = {}) =>
  ({
    id: "curio.builtin/python-computation@1",
    label: "Python Computation",
    description: "",
    category: "computation",
    editor: "code",
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    hasProvenance: true,
    inputPorts: [{ types: ["DATAFRAME"], cardinality: "1" }],
    outputPorts: [{ types: ["DATAFRAME"], cardinality: "1" }],
    ...overrides,
  }) as any;

/** What `templateDraftFromCanvasNode` does, which is module-private. */
const canvasDraft = (
  desc: any,
  code: string,
  label: string,
  kindIdOverride?: string,
) => {
  const node = { id: "n1", data: {} };
  const base = descriptorToTemplateDraft(desc, code, kindIdOverride, label);
  const config = canvasTemplateConfigFromDescriptor(desc, node, code);
  return applyCanvasTemplateConfigToTemplateDraft(base, config, label);
};

describe("Save-As source filenames", () => {
  test("a canvas node's filename comes from its template id, not a constant", () => {
    const draft = canvasDraft(descriptor(), "return ['first']", "E2E First");
    expect(draft.sourceFilename).toBe("python-computation.py");
    expect(draft.sourceFilename).not.toBe("default.py");
  });

  test("two same-typed nodes in one package get different files", () => {
    // The second Save-As into a package passes a suffixed kind id so the two
    // kinds stay distinct; the filename has to follow it.
    const first = canvasDraft(descriptor(), "return ['first']", "E2E First");
    const second = canvasDraft(
      descriptor(),
      "return ['second']",
      "E2E Second",
      "python-computation-k-abc123",
    );

    expect(second.sourceFilename).toBe("python-computation-k-abc123.py");
    expect(first.sourceFilename).not.toBe(second.sourceFilename);
    // And each keeps its own body: sharing a filename is what used to lose one.
    expect(first.sourceCode).toContain("first");
    expect(second.sourceCode).toContain("second");
  });

  test("the canvas config does not override the per-kind filename", () => {
    // Were its filename read, a constant here would put both kinds back on one file.
    const desc = descriptor();
    const config = canvasTemplateConfigFromDescriptor(desc, { id: "n1", data: {} }, "");
    expect(config.sourceFilename).toBe("");

    const base = descriptorToTemplateDraft(desc, "return [1]", "kind-x", "Kind X");
    expect(
      applyCanvasTemplateConfigToTemplateDraft(base, config, "Kind X").sourceFilename,
    ).toBe("kind-x.py");
  });

  test("a template that came from a package keeps its real filename", () => {
    // Only the no-source case changed, so an existing package's templates are
    // preserved and Save-As over one does not orphan its file.
    const desc = descriptor({
      package: { source: "sources/hexbin.py" },
    });
    expect(canvasDraft(desc, "return [1]", "Hexbin").sourceFilename).toBe("hexbin.py");
  });

  test("another template made from it has a file of its own", () => {
    // Two Data Loading nodes saved into one package: both came with
    // `data-loading.py`, and the second took the first one's file.
    const desc = descriptor({
      package: { source: "sources/hexbin.py" },
    });
    const second = canvasDraft(desc, "return [2]", "Hexbin 2", "python-computation-k-abc123");
    expect(second.sourceFilename).toBe("python-computation-k-abc123.py");
  });

  test.each([
    ["a JavaScript node", { engine: "javascript" }, "kind-x.js"],
    ["a chart", { editor: "grammar", hasCode: false, hasGrammar: true }, "kind-x.json"],
    ["a node with no editor", { editor: "none", hasCode: false }, "kind-x.md"],
  ])("%s has a file named for what it holds", (_name, overrides, filename) => {
    expect(descriptorToTemplateDraft(descriptor(overrides), "text", "kind-x", "Kind X").sourceFilename).toBe(filename);
  });

  test("the code saved is the node's own, not the one its settings opened with", () => {
    const base = descriptorToTemplateDraft(descriptor(), "return ['now']", "kind-x", "Kind X");
    const opened = canvasTemplateConfigFromDescriptor(descriptor(), { id: "n1", data: {} }, "return ['before']");
    expect(applyCanvasTemplateConfigToTemplateDraft(base, opened, "Kind X").sourceCode).toBe("return ['now']");
  });
});
