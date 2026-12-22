/**
 * Remove in the Map Editor node's workbench (#662): the features picked on
 * the map, or those a rule matches, which the rule keeps matching later. On a
 * layer of lines, picks can also be every line that meets at a corner (At a
 * point) or every line with a corner in a box (In a box) (`networkTools`).
 */
import React from "react";
import type { SelectionId } from "../../utils/references/selectionTags";
import type { FeatureEdit } from "../../utils/editFeatures/editFeatures";
import type { GeometryKind } from "../../utils/editFeatures/layerModel";
import RuleBuilder, { type RuleProps } from "./RuleBuilder";
import { PickBy, onTheMap, plural, type ModeOption, type Nouns, type RemovePick } from "./workbenchParts";
import styles from "./EditFeatures.module.css";

export default function RemoveForm({
  back,
  kind,
  nouns,
  removeBy,
  setRemoveBy,
  picked,
  rule,
  where,
  onRemove,
}: {
  back: React.ReactNode;
  kind: GeometryKind;
  nouns: Nouns;
  removeBy: RemovePick;
  setRemoveBy: (by: RemovePick) => void;
  /** The features picked. */
  picked: SelectionId[];
  rule: RuleProps;
  /** The rule as the log keeps it, or null while it is unfinished. */
  where: string | null;
  /** Writes the removal. */
  onRemove: (edit: FeatureEdit) => void;
}) {
  // At a point and In a box pick lines alone.
  const by: RemovePick = kind === "lines" || removeBy === "click" || removeBy === "rule" ? removeBy : "click";
  const more: ModeOption<RemovePick>[] =
    kind === "lines"
      ? [
          { value: "corner", label: "At a point", testId: "interaction-remove-at-a-point", tooltip: `Pick every ${nouns.one} that meets at a corner` },
          { value: "box", label: "In a box", testId: "interaction-remove-in-a-box", tooltip: `Pick the ${nouns.many} in a box you drag with Shift held` },
        ]
      : [];
  const n = by === "rule" ? rule.matches?.length ?? 0 : picked.length;
  return (
    <div className={styles.form}>
      {back}
      <span className={styles.title}>Remove {nouns.many}</span>
      <PickBy<RemovePick> current={by} choose={setRemoveBy} testId="interaction-remove-by-rule" more={more} />
      {by === "click" ? (
        <span className={styles.lead}>
          {picked.length === 0
            ? `Click ${nouns.many} ${onTheMap} to pick them. Shift-click adds one.`
            : `${plural(picked.length, nouns.one, nouns.many)} picked.`}
        </span>
      ) : by === "corner" ? (
        <span className={styles.lead}>
          {picked.length === 0
            ? `Click a corner ${onTheMap} to pick every ${nouns.one} that meets there. Shift-click adds another.`
            : `${plural(picked.length, nouns.one, nouns.many)} picked.`}
        </span>
      ) : by === "box" ? (
        <span className={styles.lead}>
          {picked.length === 0
            ? `Hold Shift and drag a box ${onTheMap}. Every ${nouns.one} with a corner in it is picked.`
            : `${plural(picked.length, nouns.one, nouns.many)} in the box.`}
        </span>
      ) : (
        <RuleBuilder lead={`Remove ${nouns.many} where`} {...rule} />
      )}
      <span className={styles.formButtons}>
        <button
          type="button"
          data-testid="interaction-remove-picked"
          className={`nodrag nopan ${styles.danger}`}
          disabled={n === 0}
          onClick={() => onRemove(by === "rule" && where ? { op: "remove", where } : { op: "remove", ids: picked })}
        >
          Remove {n > 0 ? plural(n, nouns.one, nouns.many) : nouns.many}
        </button>
      </span>
      <span className={styles.hint}>
        {by === "rule"
          ? `Kept as a rule: ${nouns.many} that match it later are removed too. The ${nouns.many} it matches are outlined, dashed, ${onTheMap}.`
          : "Each removal is an entry in the list of edits below. Switch it off or delete it to bring the features back."}
      </span>
    </div>
  );
}
