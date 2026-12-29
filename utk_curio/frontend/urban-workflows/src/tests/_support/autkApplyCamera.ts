/**
 * autk-grammar's own `applyCamera(map, camera)`, for the tests of how an
 * Autark node turns a map by the `camera` its document writes
 * (adapters/node/autkMapView): the function the node takes from the grammar it
 * runs. It is read from the grammar's CommonJS build, which loads with the five
 * packages it imports stubbed: as it loads, the build reads only autk-core's
 * `ColorMapInterpolator` (its plot options list the color schemes), and
 * `applyCamera` reads autk-core's `EARTH_RADIUS` and `crsScaleAt` (the width
 * of the world a `zoom`'s distance is measured from), all of which
 * autk-core's stub holds (`autkCoreAtLoad`), and of the map, its camera, its
 * canvas's height and its CRS (`workspaceCrs`). A suite that reads it stubs
 * them first, virtually, as every suite mocks them (tests/mockKinds.test.ts):
 *
 *     jest.mock("@urban-toolkit/autk-db", () => ({}), { virtual: true });
 *     jest.mock("@urban-toolkit/autk-map", () => ({}), { virtual: true });
 *     jest.mock("@urban-toolkit/autk-plot", () => ({}), { virtual: true });
 *     jest.mock("@urban-toolkit/autk-core", () => require("../../_support/autkApplyCamera").autkCoreAtLoad(), { virtual: true });
 *     jest.mock("@urban-toolkit/autk-compute", () => ({}), { virtual: true });
 */
import * as path from 'path';

/** autk-grammar's `applyCamera`: turns *map*'s camera as *camera* says. */
export type ApplyCamera = (map: any, camera: Record<string, unknown>) => void;

/** The grammar's CommonJS build, as the frontend installs it. */
const GRAMMAR_BUILD = path.resolve(
  __dirname, '../../../node_modules/@urban-toolkit/autk-grammar/dist/autk-grammar.umd.cjs',
);

/** autk-core's CommonJS build, as the frontend installs it. */
const AUTK_CORE_BUILD = path.resolve(
  __dirname, '../../../node_modules/@urban-toolkit/autk-core/dist/autk-core.umd.cjs',
);

/** autk-core's stub for a suite that reads the grammar's build (`autkCoreAtLoad`). */
export type AutkCoreAtLoad = {
  ColorMapInterpolator: Record<string, string>;
  EARTH_RADIUS: number;
  crsScaleAt: (crs: string, at: number[]) => { x: number; y: number };
  valueAtPath: (held: unknown, path: string) => unknown;
  isSupportedCrs: (crs: unknown) => boolean;
  crsMetresPerUnit: (crs: string) => number | null;
};

/**
 * autk-core's stub for a suite that reads the grammar's build: the real
 * `ColorMapInterpolator`, the one export the build reads as it loads, the
 * real `EARTH_RADIUS` and `crsScaleAt`, which `applyCamera` reads for a zoom,
 * and, for a camera that stands at a row, the real `valueAtPath`, by which it
 * reads the row's columns, and `isSupportedCrs` and `crsMetresPerUnit`, by
 * which it asks that the workspace is in meters.
 */
export function autkCoreAtLoad(): AutkCoreAtLoad {
  const { ColorMapInterpolator, EARTH_RADIUS, crsScaleAt, valueAtPath, isSupportedCrs, crsMetresPerUnit } = jest.requireActual(AUTK_CORE_BUILD) as AutkCoreAtLoad;
  return { ColorMapInterpolator, EARTH_RADIUS, crsScaleAt, valueAtPath, isSupportedCrs, crsMetresPerUnit };
}

/**
 * autk-grammar's `resolveCameraStand(db, map, stand, rows, crs)`: finds the
 * place a camera's `standAt` names among the *rows* of its table, puts it in
 * the CRS of the workspace *db* works in, and keeps it with *map* for the
 * `applyCamera` of the same build, as the grammar's run does.
 */
export type ResolveCameraStand = (db: any, map: any, stand: object, rows: object, crs?: string) => Promise<void>;

/** The grammar build's `resolveCameraStand`; fails when the build exports none. Read it inside a test. */
export function grammarResolveCameraStand(): ResolveCameraStand {
  const { resolveCameraStand } = jest.requireActual(GRAMMAR_BUILD) as { resolveCameraStand?: ResolveCameraStand };
  if (typeof resolveCameraStand !== 'function') {
    throw new Error(`autk-grammar's build at ${GRAMMAR_BUILD} exports no resolveCameraStand`);
  }
  return resolveCameraStand;
}

/** The grammar build's `applyCamera`; fails when the build exports none. */
export function grammarApplyCamera(): ApplyCamera {
  const { applyCamera } = jest.requireActual(GRAMMAR_BUILD) as { applyCamera?: ApplyCamera };
  if (typeof applyCamera !== 'function') {
    throw new Error(`autk-grammar's build at ${GRAMMAR_BUILD} exports no applyCamera`);
  }
  return applyCamera;
}

/**
 * autk-grammar's `resolveCameraCenter(db, map, center)`: puts a camera's
 * `center`, `[longitude, latitude]`, in the CRS of the workspace *db* works
 * in, through autk-db's transform (`rawQuery`), and keeps it with *map* for
 * the `applyCamera` of the same build.
 */
export type ResolveCameraCenter = (db: any, map: any, center: number[]) => Promise<void>;

/** The grammar build's `resolveCameraCenter`; fails when the build exports none. Read it inside a test. */
export function grammarResolveCameraCenter(): ResolveCameraCenter {
  const { resolveCameraCenter } = jest.requireActual(GRAMMAR_BUILD) as { resolveCameraCenter?: ResolveCameraCenter };
  if (typeof resolveCameraCenter !== 'function') {
    throw new Error(`autk-grammar's build at ${GRAMMAR_BUILD} exports no resolveCameraCenter`);
  }
  return resolveCameraCenter;
}
