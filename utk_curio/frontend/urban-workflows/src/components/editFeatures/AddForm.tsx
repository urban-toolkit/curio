/**
 * Add in the Map Editor node's workbench (#662): a feature drawn on the map,
 * part by part, then the layer's own properties filled in, the values it
 * holds offered as choices. A line's ends snap to the corners near them
 * unless Snap ends to corners is off (`networkTools`). While a line or an
 * area is drawn, its points are counted beside Finish.
 */
import React from "react";
import type { Geometry, PropertyDef } from "../../utils/editFeatures/editFeatures";
import { KIND_NOUN, formProblems, type GeometryKind } from "../../utils/editFeatures/layerModel";
import { partsOf } from "../../utils/editFeatures/geometryParts";
import { CORNER_REACH_PX } from "../../utils/editFeatures/networkTools";
import type { WorkbenchLayer } from "./LayerWorkbench";
import { CheckboxInput } from "./fields";
import { PropertyField, fieldHint } from "./PropertyField";
import { DrawnRow, MapRefusal, onTheMap, type Nouns } from "./workbenchParts";
import styles from "./EditFeatures.module.css";

export default function AddForm({
  back,
  active,
  kind,
  nouns,
  defs,
  drawn,
  partFor,
  texts,
  setTexts,
  onAdd,
  onAddPart,
  onCancelPart,
  onDiscard,
  snap = false,
  onSnap,
  nodeId,
}: {
  back: React.ReactNode;
  active: WorkbenchLayer;
  kind: GeometryKind;
  nouns: Nouns;
  /** The properties a new feature of the layer is asked for. */
  defs: PropertyDef[];
  /** The shape drawn, not yet added. */
  drawn: Geometry | null;
  /** Whether one more part of the shape drawn is being drawn. */
  partFor: "draft" | "picked" | null;
  texts: Record<string, string>;
  setTexts: (texts: Record<string, string>) => void;
  onAdd: () => void;
  onAddPart: () => void;
  onCancelPart: () => void;
  onDiscard: () => void;
  /** Whether a line's ends snap to the corners near them: Snap ends to corners, offered for a layer of lines. */
  snap?: boolean;
  onSnap?: (snap: boolean) => void;
  /** The Map Editor node, whose maps say what is drawn on them. */
  nodeId: string;
}) {
  const problems = formProblems(defs, texts);
  const draftParts = partsOf(drawn).length;
  return drawn && partFor !== "draft" ? (
    <div className={styles.form} data-testid="interaction-property-form">
      {back}
      <span className={styles.title}>New {nouns.one}: its properties</span>
      {draftParts > 1 ? <span className={styles.hint} data-testid="interaction-part-count">{draftParts} parts</span> : null}
      <span className={styles.hint}>
        {active.newLayer ? "The fields are the properties the layer was made with." : "The fields are the layer's columns, and the choices are the values already in it."}
      </span>
      {defs.length === 0 ? <span className={styles.hint}>This layer has no properties to fill in.</span> : null}
      {defs.map((def) => (
        <PropertyField key={def.name} def={def} value={texts[def.name] ?? ""} hint={fieldHint(def, active.fc)} testId={`interaction-field-${def.name}`} onChange={(text) => setTexts({ ...texts, [def.name]: text })} />
      ))}
      {problems.length > 0 ? <span className={styles.problem}>{problems.join(" · ")}</span> : null}
      <span className={styles.formButtons}>
        <button type="button" className={`nodrag nopan ${styles.button}`} onClick={onDiscard}>
          Discard {KIND_NOUN[kind]}
        </button>
        <button type="button" className={`nodrag nopan ${styles.button}`} data-testid="interaction-add-part" onClick={onAddPart}>
          Add another part
        </button>
        <button type="button" className={`nodrag nopan ${styles.primary}`} data-testid="interaction-form-submit" disabled={problems.length > 0} onClick={onAdd}>
          Add {nouns.one}
        </button>
      </span>
    </div>
  ) : drawn ? (
    <div className={styles.form}>
      {back}
      <span className={styles.title}>
        New {nouns.one}: part {draftParts + 1}
      </span>
      <span className={styles.lead}>
        {kind === "points"
          ? `Click ${onTheMap} to place another ${KIND_NOUN[kind]} of this ${nouns.one}.`
          : `Click ${onTheMap} to add points along the next ${KIND_NOUN[kind]}, then double-click or press Enter to finish it.`}
      </span>
      <MapRefusal nodeId={nodeId} />
      <DrawnRow nodeId={nodeId} kind={kind} nouns={nouns} />
      <span className={styles.formButtons}>
        <button type="button" className={`nodrag nopan ${styles.button}`} data-testid="interaction-cancel-part" onClick={onCancelPart}>
          Cancel this part
        </button>
      </span>
    </div>
  ) : (
    <div className={styles.form}>
      {back}
      <span className={styles.title}>Add {nouns.many}</span>
      <span className={styles.lead}>
        {kind === "points"
          ? `Click ${onTheMap} to place a ${nouns.one}.`
          : `Click ${onTheMap} to add points along the ${KIND_NOUN[kind]}, then double-click or press Enter to finish.`}
      </span>
      {kind === "lines" && onSnap ? (
        <CheckboxInput
          checked={snap}
          onChange={onSnap}
          text="Snap ends to corners"
          title={`An end within ${CORNER_REACH_PX} px of a corner joins it`}
          testId="interaction-snap"
          role="switch"
        />
      ) : null}
      <DrawnRow nodeId={nodeId} kind={kind} nouns={nouns} />
      <MapRefusal nodeId={nodeId}>
        <span className={styles.hint}>Its properties are asked for next. Drag to move the map, or press Esc to give up.</span>
      </MapRefusal>
    </div>
  );
}
