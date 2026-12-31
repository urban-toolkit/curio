/**
 * Every shipped node has an icon of its own in its package, named by its
 * `iconRef`, and draws exactly the Font Awesome icon it names, so none falls
 * back to the generic cube, draws another icon or looks like the node beside
 * it. The suite builds the palette the way the app does, through
 * `loadInstalledPackages`, with every shipped package installed, so each icon
 * is checked as the palette gets it.
 */

// vega and vega-lite ship ESM that Jest's default transform skips; this suite
// never reaches the Vega compile path (same stubbing as packagesClient.test.ts).
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

jest.mock('../../utils/authApi', () => ({
  getToken: () => 'test-token',
}));

const mockListInstalled = jest.fn();
jest.mock('../../services/packages/packagesApi', () => ({
  packagesApi: { listInstalled: (...a: unknown[]) => mockListInstalled(...a) },
}));

import fs from 'fs';
import path from 'path';
import * as solid from '@fortawesome/free-solid-svg-icons';
import * as brands from '@fortawesome/free-brands-svg-icons';
// The module the registry loads the calculator from.
import { faCalculator } from '@fortawesome/free-solid-svg-icons/faCalculator';
import '../../registry/builtinBehaviors';
import { resolveIconRef } from '../../registry/iconRegistry';
import { loadInstalledPackages } from '../../registry/packagesClient';
import { getAllNodeTypes } from '../../registry/nodeRegistry';
import type { LoaderDataType } from '../../services/datasetCatalog/loaderProfile';

const PACKAGES = path.resolve(__dirname, '../../../../../../packages');

interface ManifestTemplate {
  id: string;
  label: string;
  category: string;
  iconRef?: string;
  loadsDataset?: boolean;
  dataIconRefs?: Record<string, string>;
}

interface Manifest {
  id: string;
  name: string;
  publisher: string;
  version: string;
  templates?: ManifestTemplate[];
}

function iconRefs(value: unknown, into: Set<string>): Set<string> {
  if (Array.isArray(value)) value.forEach((v) => iconRefs(v, into));
  else if (value && typeof value === 'object') {
    for (const [key, v] of Object.entries(value)) {
      if (key === 'iconRef' && typeof v === 'string') into.add(v);
      else if (key === 'dataIconRefs') Object.values(v as Record<string, string>).forEach((ref) => into.add(ref));
      else iconRefs(v, into);
    }
  }
  return into;
}

const manifests = fs
  .readdirSync(PACKAGES)
  .filter((dir) => fs.existsSync(path.join(PACKAGES, dir, 'manifest.json')))
  .map((dir): [string, Manifest] => [
    dir,
    JSON.parse(fs.readFileSync(path.join(PACKAGES, dir, 'manifest.json'), 'utf8')),
  ]);

const refs = manifests.flatMap(([dir, manifest]) =>
  [...iconRefs(manifest, new Set())].map((ref): [string, string] => [dir, ref]),
);

const majorOf = (dir: string) => Number(dir.slice(dir.lastIndexOf('@') + 1));

/** Each shipped template that names an icon: `[dir, descriptor id, iconRef]`. */
const tiles = manifests.flatMap(([dir, manifest]) =>
  (manifest.templates ?? [])
    .filter((t) => typeof t.iconRef === 'string')
    .map((t): [string, string, string] => [dir, `${manifest.id}/${t.id}@${majorOf(dir)}`, t.iconRef as string]),
);

/** The one icon Curio brings itself. */
const CUBE = 'fa-solid:cube';

const PACKS: Record<string, { index: object; folder: string }> = {
  'fa-solid': { index: solid, folder: '@fortawesome/free-solid-svg-icons' },
  'fa-brands': { index: brands, folder: '@fortawesome/free-brands-svg-icons' },
};

/** `map-location-dot` -> `faMapLocationDot`, the name Font Awesome exports it under. */
function exportName(name: string): string {
  return `fa${name
    .split('-')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join('')}`;
}

/**
 * The Font Awesome object `ref` names: the pack's own export for the cube, and
 * the export of the icon's module, which the registry loads, for any other.
 */
async function namedIcon(ref: string): Promise<unknown> {
  const [pack, name] = ref.split(':');
  const exported = exportName(name);
  if (ref === CUBE) return (PACKS[pack].index as Record<string, unknown>)[exported];
  const loaded = await import(`${PACKS[pack].folder}/${exported}`);
  return loaded[exported];
}

/** What `GET /api/packages` answers for one shipped package. */
function installed(dir: string, manifest: Manifest) {
  const major = majorOf(dir);
  return {
    packageId: manifest.id,
    major,
    version: manifest.version,
    name: manifest.name,
    publisher: manifest.publisher,
    description: '',
    license: null,
    permissions: [],
    lineage: null,
    templates: (manifest.templates ?? []).map((t) => ({
      id: `${manifest.id}/${t.id}@${major}`,
      templateId: t.id,
      label: t.label,
      category: t.category,
      engine: 'python' as const,
      description: '',
      icon: null,
      iconRef: t.iconRef ?? null,
      dataIconRefs: t.dataIconRefs ?? null,
      behavior: null,
      paletteOrder: null,
      editor: 'code' as const,
      hasCode: true,
      hasWidgets: false,
      hasGrammar: false,
      grammarId: null,
      badge: null,
      inputPorts: [],
      outputPorts: [],
      source: null,
      bidirectional: false,
      containerStyle: null,
      hasProvenance: null,
    })),
  };
}

describe('shipped package icons', () => {
  beforeAll(async () => {
    mockListInstalled.mockResolvedValue({
      packages: manifests.map(([dir, manifest]) => installed(dir, manifest)),
    });
    await loadInstalledPackages();
  });

  it('finds the shipped packages', () => {
    expect(refs.some(([dir]) => dir === 'curio.media@1')).toBe(true);
    expect(tiles.some(([dir]) => dir === 'curio.builtin@1')).toBe(true);
    expect(tiles.some(([dir]) => dir === 'curio.rasterization@1')).toBe(true);
    expect(tiles.some(([dir]) => dir === 'curio.vega-lite@1')).toBe(true);
  });

  it.each(manifests)('%s gives each of its nodes an icon, no two the same', (_dir, manifest) => {
    const templates = manifest.templates ?? [];
    expect(templates.filter((t) => !t.iconRef || t.iconRef === CUBE).map((t) => t.id)).toEqual([]);
    const sharing = templates.filter((t) => templates.some((other) => other !== t && other.iconRef === t.iconRef));
    expect(sharing.map((t) => `${t.id}: ${t.iconRef}`)).toEqual([]);
  });

  it('Data Loading names an icon for each type of data a loader can load', () => {
    const loader = manifests.find(([dir]) => dir === 'curio.builtin@1')![1].templates!.find((t) => t.id === 'data-loading')!;
    const types: Record<Exclude<LoaderDataType, 'unknown'>, true> = {
      geojson: true, shp: true, gpkg: true, csv: true, parquet: true, geotiff: true, netcdf: true, json: true,
      osm: true, collection: true, gtfs: true, bundle: true, onnx: true, dataframe: true, geodataframe: true, raster: true,
    };
    expect(Object.keys(loader.dataIconRefs ?? {}).sort()).toEqual(Object.keys(types).sort());
    expect(Object.values(loader.dataIconRefs ?? {})).not.toContain(CUBE);
    const descriptor = getAllNodeTypes().find((d) => d.id === 'curio.builtin/data-loading@1');
    expect(descriptor?.dataIconRefs).toEqual(loader.dataIconRefs);
  });

  it.each(refs)('%s names an icon Curio draws: %s', async (_dir, ref) => {
    const named = await namedIcon(ref);
    expect(named).toBeDefined();
    expect(resolveIconRef(ref)).toBe(named);
  });

  it.each(tiles)('%s: the palette tile of %s draws %s', async (_dir, id, ref) => {
    const descriptor = getAllNodeTypes().find((d) => d.id === id);
    expect(descriptor).toBeDefined();
    expect(descriptor?.icon).toBe(await namedIcon(ref));
  });

  it("draws Rasterization's Raster Calculator with the calculator", () => {
    const descriptor = getAllNodeTypes().find((d) => d.id === 'curio.rasterization/raster-calculator@1');
    expect(descriptor?.icon).toBe(faCalculator);
  });
});
