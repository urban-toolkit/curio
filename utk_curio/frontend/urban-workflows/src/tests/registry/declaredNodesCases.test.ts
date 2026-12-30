/**
 * The canvas decides what a node is by what its template declares, as the
 * backend does: `registry/declaredNodes.cases.json` holds the cases, and
 * `test_projects/test_declared_node_cases.py` runs the same cases through the
 * backend's rules.
 *
 * The case packages are registered as the app registers installed packages
 * (`registerPackageTemplates`), beside `curio.builtin@1` read from
 * `packages/`. The rules are required inside the tests, so a checkout without
 * one fails each test on its own.
 */
import fs from 'fs';
import path from 'path';

// vega and vega-lite ship ESM that Jest's default transform skips; the
// registry path here never compiles a chart.
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

import cases from '../../registry/declaredNodes.cases.json';
// First, as in packagesClient.test.ts: imported after packagesClient, the
// built-in behaviors would be read while the node adapters still load.
import '../../registry/builtinBehaviors';
import { registerPackageTemplates } from '../../registry/packagesClient';
import { clearPackageNodes, tryGetNodeDescriptor } from '../../registry/nodeRegistry';

const PACKAGES = path.resolve(__dirname, '../../../../../../packages');

type ManifestTemplate = {
  id: string;
  label?: string;
  category: string;
  engine?: string;
  editor: string;
  behavior?: string;
  grammarId?: string;
  hasCode?: boolean;
  hasGrammar?: boolean;
  hasWidgets?: boolean;
  loadsDataset?: boolean;
  source?: string;
  inputPorts: Array<{ types: string[]; cardinality?: string }>;
  outputPorts: Array<{ types: string[]; cardinality?: string }>;
};

type Manifest = {
  id: string;
  name?: string;
  version?: string;
  publisher?: string;
  compatibility?: { major?: number };
  templates: ManifestTemplate[];
};

/** A manifest as `GET /api/packages` lists it, the shape the registry reads. */
function listed(manifest: Manifest) {
  const major = manifest.compatibility?.major ?? 1;
  return {
    packageId: manifest.id,
    major,
    version: manifest.version ?? '1.0.0',
    name: manifest.name ?? manifest.id,
    publisher: manifest.publisher ?? '',
    description: '',
    license: null,
    permissions: [],
    lineage: null,
    templates: manifest.templates.map((t) => ({
      id: `${manifest.id}/${t.id}@${major}`,
      templateId: t.id,
      label: t.label ?? t.id,
      category: t.category,
      engine: (t.engine === 'javascript' ? 'javascript' : 'python') as 'python' | 'javascript',
      description: '',
      icon: null,
      iconRef: null,
      behavior: t.behavior ?? null,
      paletteOrder: null,
      editor: t.editor as 'code' | 'widgets' | 'grammar' | 'none',
      hasCode: Boolean(t.hasCode),
      hasWidgets: Boolean(t.hasWidgets),
      hasGrammar: Boolean(t.hasGrammar),
      grammarId: t.grammarId ?? null,
      badge: null,
      loadsDataset: Boolean(t.loadsDataset),
      inputPorts: t.inputPorts,
      outputPorts: t.outputPorts,
      source: t.source ?? null,
      bidirectional: false,
      containerStyle: null,
      hasProvenance: null,
    })),
  };
}

type Case = {
  name: string;
  type: string;
  content?: string;
  passThrough: boolean;
  nonProducing: boolean;
  loadsData: boolean;
};

const BUILTIN: Manifest = JSON.parse(
  fs.readFileSync(path.join(PACKAGES, 'curio.builtin@1', 'manifest.json'), 'utf8'),
);
const PACKAGES_OF_THE_CASES = cases.packages as unknown as Manifest[];
const CASES = cases.cases as unknown as Case[];

/** The behavior the registered template of *nodeType* declares. */
function behaviorOf(nodeType: string): string | undefined {
  return (tryGetNodeDescriptor(nodeType) as unknown as { behavior?: string } | undefined)?.behavior;
}

/** Whether the registered template of *nodeType* declares `loadsDataset`. */
function loadsDatasetOf(nodeType: string): boolean | undefined {
  return (tryGetNodeDescriptor(nodeType) as unknown as { loadsDataset?: boolean } | undefined)?.loadsDataset;
}

beforeAll(() => {
  clearPackageNodes();
  registerPackageTemplates([listed(BUILTIN), ...PACKAGES_OF_THE_CASES.map(listed)]);
});

afterAll(() => clearPackageNodes());

test('a registered template keeps the behavior its manifest declares', () => {
  expect(behaviorOf('curio.builtin/data-pool@1')).toBe('data-pool');
  expect(behaviorOf('acme.tools/pool@1')).toBe('data-pool');
  expect(behaviorOf('acme.tools/data-pool@1')).toBe('code');
  expect(behaviorOf('acme.tools/bare@1')).toBeUndefined();
});

test('a registered template keeps the loadsDataset flag its manifest declares', () => {
  expect(loadsDatasetOf('curio.builtin/data-loading@1')).toBe(true);
  expect(loadsDatasetOf('acme.tools/fetch-parcels@1')).toBe(true);
  expect(loadsDatasetOf('acme.tools/geocode@1')).toBe(true);
  expect(loadsDatasetOf('acme.tools/fetch-roads@1')).toBeUndefined();
  expect(loadsDatasetOf('acme.tools/data-loading@1')).toBeUndefined();
  expect(loadsDatasetOf('curio.builtin/python-computation@1')).toBeUndefined();
});

test("the canvas sends a Data Pool's inputs for their tabs to the nodes that go by them, as a run on the server gives them", () => {
  const { goesByTabs, isDataPoolNodeType } = require('../../registry/declaredNodes');
  const types = [...new Set(CASES.map(({ type }) => type))];

  expect(Object.fromEntries(types.filter(goesByTabs).map((type) => [type, goesByTabs(type)]))).toEqual(cases.goesByTabs);
  expect(types.filter(isDataPoolNodeType)).toEqual(cases.dataPools);
});

describe('the canvas rules that read what a template declares', () => {
  test('a dataset dropped on a node applies to it as to Data Loading when its template loads data', () => {
    const { canApplyDatasetToNode } = require('../../services/datasetCatalog/datasetApplication');
    // A package's own loader: its template declares loadsDataset.
    expect(canApplyDatasetToNode({ nodeType: 'acme.tools/fetch-parcels@1' })).toBe(true);
    expect(canApplyDatasetToNode({ nodeType: 'acme.tools/geocode@1' })).toBe(true);
    // Named like Data Loading, but a node with an input, and no code to apply it to.
    expect(canApplyDatasetToNode({ nodeType: 'acme.tools/data-loading@1' })).toBe(false);
    // The data category with no input port, but no loadsDataset, and no code to apply it to.
    expect(canApplyDatasetToNode({ nodeType: 'acme.tools/fetch-roads@1' })).toBe(false);
    expect(canApplyDatasetToNode({ nodeType: 'curio.builtin/data-loading@1' })).toBe(true);
  });

  test("the nodes after a package's loader are the dataset's consumers, as after Data Loading", () => {
    const { selectDatasetDownstreamUsage } = require('../../services/datasetLineage/datasetLineageResolver');
    const consumers = (loaderType: string) =>
      selectDatasetDownstreamUsage({
        datasetId: 'acme.parcels',
        nodes: [
          { data: { nodeId: 'loader', nodeType: loaderType, datasetRefs: ['acme.parcels'] } },
          { data: { nodeId: 'after', nodeType: 'curio.builtin/python-computation@1' } },
        ],
        edges: [{ source: 'loader', target: 'after' }],
      }).consumingNodes.map((n: { nodeId: string }) => n.nodeId);

    expect(consumers('acme.tools/fetch-parcels@1')).toEqual(['after']);
    expect(consumers('acme.tools/geocode@1')).toEqual(['after']);
    expect(consumers('acme.tools/data-loading@1')).toEqual(['loader']);
    expect(consumers('acme.tools/fetch-roads@1')).toEqual(['loader']);
    expect(consumers('curio.builtin/data-loading@1')).toEqual(['after']);
  });
});

/**
 * What the canvas alone asks of a node: whether it is a Data Pool or a Map
 * Editor, whether its code is JavaScript, and whether it runs with nothing of
 * its package, as a chart, a map, a Simple View or a Data Pool does.
 */
describe('a copy of a built-in node is that node to the canvas, and one named like it is not', () => {
  const asked = (nodeType: string | null | undefined) => {
    const {
      isDataPoolNodeType,
      isMapEditorNodeType,
      runsJavaScript,
      runsWithoutItsPackage,
    } = require('../../registry/declaredNodes');
    return Object.entries({
      'a Data Pool': isDataPoolNodeType(nodeType),
      'a Map Editor': isMapEditorNodeType(nodeType),
      'runs JavaScript': runsJavaScript(nodeType),
      'needs nothing of its package': runsWithoutItsPackage(nodeType),
    }).filter(([, is]) => is).map(([name]) => name);
  };

  test.each([
    ['curio.builtin/data-pool@1', ['a Data Pool', 'needs nothing of its package']],
    ['acme.tools/pool@1', ['a Data Pool', 'needs nothing of its package']],
    ['acme.tools/data-pool@1', []],
    ['curio.builtin/edit-features@1', ['a Map Editor']],
    ['acme.tools/retouch@1', ['a Map Editor']],
    ['curio.builtin/js-computation@1', ['runs JavaScript']],
    ['acme.tools/script@1', ['runs JavaScript']],
    ['curio.builtin/vis-vega@1', ['needs nothing of its package']],
    ['curio.builtin/vis-simple@1', ['needs nothing of its package']],
    ['curio.builtin/autk-grammar@1', ['needs nothing of its package']],
    ['acme.tools/chart@1', ['needs nothing of its package']],
    ['acme.tools/table@1', ['needs nothing of its package']],
    ['acme.tools/map@1', ['needs nothing of its package']],
    ['acme.tools/vis-vega@1', []],
    ['acme.tools/download@1', []],
    ['curio.builtin/data-summary@1', []],
    ['curio.builtin/note@1', []],
    ['acme.tools/bare@1', []],
    ['acme.tools/missing@1', []],
  ])('%s: %j', (nodeType, is) => {
    expect(asked(nodeType)).toEqual(is);
  });

  test('a type no template answers for is the built-in node by its id', () => {
    expect(asked('curio.builtin/data-pool@7')).toEqual(['a Data Pool']);
    expect(asked('curio.builtin/edit-features')).toEqual(['a Map Editor']);
    expect(asked('curio.builtin/js-computation@7')).toEqual(['runs JavaScript']);
    for (const none of [null, undefined, '']) expect(asked(none)).toEqual([]);
  });
});

describe.each(CASES)('$name', (c) => {
  test('the canvas decides it as the backend does', () => {
    const { isPassThroughNode } = require('../../utils/dashboardLayout');
    const { isNonProducingNodeType } = require('../../utils/saveOutputDataset');
    const { loadsData } = require('../../registry/declaredNodes');

    const node = { id: 'n', type: c.type, data: { nodeId: 'n', nodeType: c.type, code: c.content ?? '' } };
    expect({
      passThrough: isPassThroughNode(node),
      nonProducing: isNonProducingNodeType(c.type),
      loadsData: loadsData(c.type),
    }).toEqual({
      passThrough: c.passThrough,
      nonProducing: c.nonProducing,
      loadsData: c.loadsData,
    });
  });
});
