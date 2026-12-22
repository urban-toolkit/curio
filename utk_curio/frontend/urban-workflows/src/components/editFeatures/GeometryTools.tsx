/**
 * The geometry tools of a feature picked in the Map Editor node's Edit (#662):
 * one way at a time of what a drag on the map does, panning it, moving the
 * feature's points or moving it whole, and a part added to it. A line can be
 * split too, where a click on the map lands (`networkTools`). A hint says how
 * to use the way picked, or why the last gesture on the map was refused. A
 * feature of several parts that no osm_id tells apart keeps its shape: the
 * tools are off, and the hint says why (#1092).
 */
import React from "react";
import { faBezierCurve, faHand, faScissors, faUpDownLeftRight } from "@fortawesome/free-solid-svg-icons";
import { KIND_NOUN, type EditedFeature, type GeometryKind } from "../../utils/editFeatures/layerModel";
import { partsOf } from "../../utils/editFeatures/geometryParts";
import { DrawnRow, MapRefusal, ModeSwitch, onTheMap, type ModeOption, type Nouns } from "./workbenchParts";
import styles from "./EditFeatures.module.css";

/** How the picked feature's shape is changed, or null: none, and a drag pans the map. */
export type ShapeMode = "reshape" | "move" | "split" | null;

/** How many of the columns a split leaves out its hint names, before it counts the rest. */
const LEFT_NAMED = 3;

/** What Split's hint says of *left*, the columns whose values are lists or objects, which the part after the click goes without. */
function leftWords(left: readonly string[]): string {
  if (left.length === 0) return "";
  const named = left.length > LEFT_NAMED + 1 ? [...left.slice(0, LEFT_NAMED), `${left.length - LEFT_NAMED} more columns`] : left;
  const words = named.length === 1 ? named[0] : `${named.slice(0, -1).join(", ")} or ${named[named.length - 1]}`;
  return `, but no ${words}: a list or an object is not copied`;
}

export default function GeometryTools({
  kind,
  nouns,
  feature,
  idColumn,
  refusal = null,
  shapeMode,
  onShapeMode,
  partsToRemove,
  splitLeaves = [],
  partFor,
  onAddPart,
  onCancelPart,
  nodeId,
}: {
  kind: GeometryKind;
  nouns: Nouns;
  /** The feature picked. */
  feature: EditedFeature;
  /** The column the layer names its features by, whose next value the part after a split takes. */
  idColumn?: string;
  /** Why its shape cannot be changed on the map, which turns the tools off; null when it can. */
  refusal?: string | null;
  shapeMode: ShapeMode;
  onShapeMode: (mode: ShapeMode) => void;
  /** Whether a row of the feature holds several parts, one of which an alt-click inside it removes. */
  partsToRemove: boolean;
  /** The columns the part after a split goes without: their values are lists or objects. */
  splitLeaves?: readonly string[];
  /** Whether a part is being drawn for the picked feature. */
  partFor: "draft" | "picked" | null;
  onAddPart: () => void;
  onCancelPart: () => void;
  /** The Map Editor node, whose maps say what is drawn on them and why they refused a gesture. */
  nodeId: string;
}) {
  const parts = partsOf(feature.geometry).length;
  const off = refusal !== null;
  const modes: ModeOption<"pan" | "reshape" | "move" | "split">[] = [
    { value: "pan", label: "Pan", icon: faHand, testId: "interaction-pan" },
    { value: "reshape", label: kind === "points" ? "Move point" : "Move points", icon: faBezierCurve, testId: "interaction-reshape", disabled: off },
    // A point is one corner: moving it whole is moving its point.
    ...(kind === "points" ? [] : [{ value: "move" as const, label: `Move whole ${nouns.one}`, icon: faUpDownLeftRight, testId: "interaction-move", disabled: off }]),
    ...(kind === "lines"
      ? [{ value: "split" as const, label: "Split", icon: faScissors, testId: "interaction-split", disabled: off, tooltip: `Split the ${nouns.one} where you click` }]
      : []),
  ];
  return (
    <div className={styles.section}>
      <div className={styles.sectionHead}>
        Geometry
        {feature.status === "redrawn" ? (
          <span className={styles.changed} data-tone="stale">
            changed
          </span>
        ) : null}
      </div>
      <ModeSwitch label="Shape" value={off ? "pan" : shapeMode ?? "pan"} options={modes} onChange={(mode) => onShapeMode(mode === "pan" ? null : mode)} />
      <span className={styles.toolRow}>
        {partFor === "picked" && !off ? (
          <button type="button" className={`nodrag nopan ${styles.button}`} data-testid="interaction-cancel-part" onClick={onCancelPart}>
            Cancel the new part
          </button>
        ) : (
          <button type="button" className={`nodrag nopan ${styles.button}`} data-testid="interaction-add-part" disabled={off} onClick={onAddPart}>
            + Add a part
          </button>
        )}
        {parts > 1 ? (
          <span className={styles.hint} data-testid="interaction-part-count">
            {parts} parts
          </span>
        ) : null}
      </span>
      <DrawnRow nodeId={nodeId} kind={kind} nouns={nouns} />
      <MapRefusal nodeId={nodeId}>
        <span className={styles.hint} data-testid={off ? "interaction-parts-untold" : undefined}>
          {off
            ? refusal
            : partFor === "picked"
            ? kind === "points"
              ? `Click ${onTheMap} to place the new ${KIND_NOUN[kind]}. It joins this ${nouns.one}.`
              : `Draw the new part ${onTheMap}: click to add points, then double-click or press Enter. It joins this ${nouns.one}.`
            : shapeMode === null
            ? `Pick ${kind === "points" ? "Move point to move it" : `Move points${kind === "lines" ? "," : " or"} Move whole ${nouns.one}${kind === "lines" ? " or Split" : ""} to change its shape`}. Until then, a drag ${onTheMap} pans it.`
            : shapeMode === "reshape"
            ? kind === "points"
              ? `Drag the ${nouns.one} ${onTheMap} to move it. The change is kept when you let go.`
              : `Drag its points ${onTheMap}. Click or drag a midpoint to add one, and alt-click a point to delete it${partsToRemove ? ", or inside a part to remove that part" : ""}. Each change is kept when you let go.`
            : shapeMode === "split"
            ? `Click the ${nouns.one} ${onTheMap} where it should split. Both parts keep its values; the part after the click gets the next ${idColumn ?? "id"}${leftWords(splitLeaves)}.`
            : `Hold shift and drag the ${nouns.one} ${onTheMap} to move it. A drag without shift pans the map.`}
        </span>
      </MapRefusal>
    </div>
  );
}
