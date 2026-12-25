/**
 * One definition of what can be done to a project (#221).
 *
 * The projects page had two surfaces rendering hand-written lists, and only one
 * consulted ``archived_at``: the detail drawer offered Archive OR Delete
 * depending on state, while the right-click menu hardcoded five items and
 * offered both to everything. The same project was told two different things
 * about what could be done to it.
 *
 * Archive itself was then removed (#261). What is left is whose the project is,
 * and whether it is kept for a guest's visit: the single source is what keeps
 * the two surfaces honest about both, and these cases guard it.
 */
import { projectActions } from "../../pages/projects/projectActions";

const ids = () => projectActions().map((a) => a.id);

describe("projectActions", () => {
  it("names Open the way the drawer does", () => {
    // The drawer's primary button reads "Open dataflow"; the menu said "Open".
    expect(projectActions()[0]).toEqual({ id: "open", label: "Open dataflow" });
    const drawer = require("fs").readFileSync(
      require("path").resolve(__dirname, "../../pages/projects/ProjectsList.tsx"),
      "utf8",
    );
    expect(drawer).toContain("Open dataflow");
  });

  test("a project the user made offers five actions", () => {
    // No Archive, and no copy to the account it is in already.
    expect(ids()).toEqual(["open", "rename", "categories", "duplicate", "delete"]);
  });

  test("one of Curio's offers Open dataflow and Copy to my account, and nothing that changes it", () => {
    // Curio's own account owns it: everyone opens it, and keeps a change on a
    // copy of theirs. The server refuses the rest, for the callers that never
    // see this list.
    expect(projectActions({ ownedByCurio: true })).toEqual([
      { id: "open", label: "Open dataflow" },
      { id: "copy", label: "Copy to my account" },
    ]);
  });

  test("an unset flag reads as an ordinary project", () => {
    // An answer that names no owner must not silently lose Delete.
    expect(projectActions({}).map((a) => a.id)).toEqual(ids());
    expect(projectActions({ ownedByCurio: undefined }).map((a) => a.id)).toEqual(ids());
    expect(projectActions({ ownedByCurio: false }).map((a) => a.id)).toEqual(ids());
  });

  test("delete is marked destructive", () => {
    // Drives the confirm dialog and the danger styling on both surfaces, so a
    // surface cannot render it as an ordinary button.
    expect(projectActions().find((a) => a.id === "delete")?.destructive).toBe(true);
  });

  test("nothing else is destructive", () => {
    const others = projectActions().filter((a) => a.id !== "delete");
    expect(others.every((a) => !a.destructive)).toBe(true);
  });

  test("the way out comes last, when it is offered at all", () => {
    // The order the catalogs already use: every way on is offered before the
    // way out.
    const list = projectActions();
    expect(list[list.length - 1].id).toBe("delete");
  });

  test("delete is labelled plainly", () => {
    // "Delete forever" earned its keep only while Archive sat next to it as the
    // softer-sounding option (#261). The confirm dialog states the permanence.
    expect(projectActions().find((a) => a.id === "delete")?.label).toBe("Delete");
  });

  test("every action has a label", () => {
    for (const action of [...projectActions(), ...projectActions({ ownedByCurio: true })]) {
      expect(action.label.trim()).not.toBe("");
    }
  });
});
