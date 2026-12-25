/**
 * What can be done to a project, in one place.
 *
 * The projects page had two surfaces rendering hand-written action lists, and
 * only one of them consulted ``archived_at``: the detail drawer offered Archive
 * OR Delete depending on state, while the right-click menu hardcoded five items
 * and offered both to everything. So the same project simultaneously said "you
 * may only archive this" and "you may delete this outright" (#221).
 *
 * Nothing structural made them agree, which is why they drifted. Both now
 * render this list, so a change reaches both or neither. Keep it that way: any
 * new action belongs here, not on one surface.
 */

export type ProjectActionId =
  | "open"
  | "copy"
  | "rename"
  | "categories"
  | "duplicate"
  | "delete";

export interface ProjectAction {
  id: ProjectActionId;
  label: string;
  /** Needs a confirmation, and is styled as a way out rather than a way on. */
  destructive?: boolean;
}

/** What changes what may be done to a project. */
export interface ProjectActionState {
  /** One of the dataflows Curio ships, which its own account owns. */
  ownedByCurio?: boolean;
  /** A hosted guest's own new dataflow, which the server drops when it
   *  starts again: no one deletes it before. */
  keptForVisit?: boolean;
}

/**
 * The actions available for a project, in the order they are shown.
 *
 * Destructive last, matching the order the catalogs already use — the way out
 * is offered after every way on.
 *
 * Archive used to make this conditional, and was removed (#261) because it
 * never cleared — no restore route, no unarchive action — so it was a second
 * permanent state that merely read as the cautious one next to deletion.
 * "Delete" dropped its "forever" along with it: with no softer-sounding sibling
 * to contrast against, the plain verb plus the ``Permanently delete "…"?``
 * confirmation carries it.
 *
 * One of Curio's dataflows is in every account's gallery and belongs to none of
 * them: it is opened, and copied to the account, whose copy has every action.
 * The server refuses the rest, for the callers that never see this list. A
 * hosted guest's own new dataflow offers no Delete: the server drops it when it
 * starts again.
 */
export function projectActions(state: ProjectActionState = {}): ProjectAction[] {
  // The drawer's primary button's words: one action, one name, on both
  // surfaces that offer it.
  const open: ProjectAction = { id: "open", label: "Open dataflow" };
  if (state.ownedByCurio) return [open, { id: "copy", label: "Copy to my account" }];
  return [
    open,
    { id: "rename", label: "Rename" },
    { id: "categories", label: "Edit categories" },
    { id: "duplicate", label: "Duplicate" },
    ...(state.keptForVisit ? [] : [{ id: "delete" as const, label: "Delete", destructive: true }]),
  ];
}
