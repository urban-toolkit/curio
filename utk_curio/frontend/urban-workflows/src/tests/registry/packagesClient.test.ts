/**
 * Regression guard for `registerPackageTemplates` (the conversion path from manifest
 * payload → `NodeDescriptor`). The 9-commit catalog refactor moved every
 * built-in node through this function; without this test, descriptor capabilities
 * that the old `descriptors.ts` carried can be silently dropped from the
 * manifest schema and not caught until a user hits the missing behaviour.
 *
 * The fixture is a hand-written subset of `packages/curio.builtin@1/manifest.json`
 * — small enough to read in one screen, large enough to exercise:
 *   - bidirectional handles (vis-vega)
 *   - container overrides (data-pool: the fixture gives it a 50x180 icon-only
 *     container, since no shipped template declares one)
 *   - editor === 'none' → adapter.editor must be null
 *   - 'N' icon for [1,n] cardinality (data-loading output, data-pool input)
 *   - badge passthrough (vega), behavior/icon registry lookups
 */

import {
  faChartLine,
  faNoteSticky,
  faServer,
  faUpload,
} from '@fortawesome/free-solid-svg-icons';
import { Position } from 'reactflow';

// vega and vega-lite ship ESM that Jest's default transform skips. Stubbing
// them here is safe: this suite only exercises manifest → descriptor wiring,
// never the Vega-Lite compile path that vegaLiteAdapter pulls in.
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

import '../../registry/builtinBehaviors'; // side-effect: registers the built-in behaviors
import '../../registry/iconRegistry'; // side-effect: registers FA icons used by the fixture
import { registerPackageTemplates } from '../../registry/packagesClient';
import { clearPackageNodes, removedTypeMessage } from '../../registry/nodeRegistry';
import { getBehavior } from '../../registry/behaviorRegistry';

const FIXTURE_PACK = {
  packageId: 'curio.builtin',
  major: 1,
  version: '1.0.0',
  name: 'Curio Built-in Nodes',
  publisher: 'Curio',
  description: '',
  license: 'MIT',
  permissions: [],
  lineage: null,
  templates: [
    {
      id: 'curio.builtin/data-loading@1',
      templateId: 'data-loading',
      label: 'Data Loading',
      category: 'data',
      engine: 'python' as const,
      description: '',
      icon: null,
      iconRef: 'fa-solid:upload',
      behavior: 'code',
      paletteOrder: 0,
      editor: 'code' as const,
      hasCode: true,
      hasWidgets: true,
      hasGrammar: false,
      grammarId: null,
      badge: null,
      inputPorts: [],
      outputPorts: [{ types: ['DATAFRAME', 'GEODATAFRAME', 'RASTER'], cardinality: '[1,n]' }],
      source: null,
      bidirectional: false,
      containerStyle: null,
      hasProvenance: null,
    },
    {
      id: 'curio.builtin/vis-vega@1',
      templateId: 'vis-vega',
      label: 'Vega-Lite',
      category: 'vis_grammar',
      engine: 'python' as const,
      description: '',
      icon: null,
      iconRef: 'fa-solid:chart-line',
      behavior: 'vega',
      paletteOrder: 7,
      editor: 'grammar' as const,
      hasCode: false,
      hasWidgets: true,
      hasGrammar: true,
      grammarId: 'vega-lite',
      badge: 'VEGA',
      inputPorts: [{ types: ['DATAFRAME'], cardinality: '1' }],
      outputPorts: [{ types: ['DATAFRAME'], cardinality: '1' }],
      source: null,
      bidirectional: true,
      containerStyle: null,
      hasProvenance: true,
    },
    {
      id: 'curio.builtin/data-pool@1',
      templateId: 'data-pool',
      label: 'Data Pool',
      category: 'data',
      engine: 'python' as const,
      description: '',
      icon: null,
      iconRef: 'fa-solid:server',
      behavior: 'data-pool',
      paletteOrder: 13,
      editor: 'none' as const,
      hasCode: false,
      hasWidgets: false,
      hasGrammar: false,
      grammarId: null,
      badge: null,
      inputPorts: [{ types: ['DATAFRAME', 'GEODATAFRAME'], cardinality: '[1,n]' }],
      outputPorts: [{ types: ['DATAFRAME', 'GEODATAFRAME'], cardinality: '1' }],
      source: null,
      bidirectional: true,
      containerStyle: { nodeWidth: 50, nodeHeight: 180, noContent: true },
      hasProvenance: null,
    },
  ],
};

describe('registerPackageTemplates → NodeDescriptor', () => {
  beforeEach(() => clearPackageNodes());

  test('data-loading: code editor, upload icon, N output cardinality, no badge for built-in', () => {
    const [dl] = registerPackageTemplates([FIXTURE_PACK]);
    expect(dl.id).toBe('curio.builtin/data-loading@1');
    expect(dl.icon).toBe(faUpload);
    expect(dl.badge).toBeUndefined();
    expect(dl.adapter.outputIconType).toBe('N');
    expect(dl.adapter.editor).not.toBeNull();
  });

  test('vis-vega: bidirectional handle, badge="VEGA", grammarId="vega-lite", hasProvenance=true', () => {
    const [, vega] = registerPackageTemplates([FIXTURE_PACK]);
    expect(vega.id).toBe('curio.builtin/vis-vega@1');
    expect(vega.icon).toBe(faChartLine);
    expect(vega.badge).toBe('VEGA');
    expect(vega.grammarId).toBe('vega-lite');
    expect(vega.hasProvenance).toBe(true);
    // Bidirectional adds a third handle on top of the standard in/out pair.
    expect(vega.adapter.handles).toHaveLength(3);
  });

  test('data-pool: editor=null (none), 50x180 container, custom icon, N input', () => {
    const [, , pool] = registerPackageTemplates([FIXTURE_PACK]);
    expect(pool.id).toBe('curio.builtin/data-pool@1');
    expect(pool.icon).toBe(faServer);
    expect(pool.adapter.editor).toBeNull();
    expect(pool.adapter.container.nodeWidth).toBe(50);
    expect(pool.adapter.container.nodeHeight).toBe(180);
    expect(pool.adapter.container.noContent).toBe(true);
    // Its one input port takes several edges, so it grows a circle per edge.
    expect(pool.adapter.inputIconType).toBe('N');
  });
});

describe('a template with no port', () => {
  beforeEach(() => clearPackageNodes());

  test('has no handle, so no edge reaches it or leaves it', () => {
    const portless = {
      ...FIXTURE_PACK.templates[0],
      id: 'curio.builtin/portless@1',
      templateId: 'portless',
      label: 'Portless',
      category: 'flow',
      iconRef: 'fa-solid:cube',
      behavior: null,
      paletteOrder: 12,
      editor: 'none' as const,
      hasCode: false,
      inputPorts: [],
      outputPorts: [],
    };
    const [descriptor] = registerPackageTemplates([{ ...FIXTURE_PACK, templates: [portless] }]);
    expect(descriptor.adapter.handles).toEqual([]);
    expect(descriptor.adapter.inputIconType).toBeUndefined();
    expect(descriptor.adapter.outputIconType).toBeUndefined();
    expect(descriptor.adapter.editor).toBeNull();
  });
});

describe('the built-in Note', () => {
  beforeEach(() => clearPackageNodes());

  test('takes no edge, has no editor, and draws with its own behavior and icon', () => {
    const note = {
      ...FIXTURE_PACK.templates[0],
      id: 'curio.builtin/note@1',
      templateId: 'note',
      label: 'Note',
      category: 'flow',
      iconRef: 'fa-solid:note-sticky',
      behavior: 'note',
      paletteOrder: 17,
      editor: 'none' as const,
      hasCode: false,
      hasWidgets: false,
      inputPorts: [],
      outputPorts: [],
    };
    const [descriptor] = registerPackageTemplates([{ ...FIXTURE_PACK, templates: [note] }]);
    expect(getBehavior('note')).toBeDefined();
    expect(descriptor.adapter.useNodeBehavior).toBe(getBehavior('note'));
    expect(descriptor.adapter.handles).toEqual([]);
    expect(descriptor.adapter.editor).toBeNull();
    expect(descriptor.icon).toBe(faNoteSticky);
  });
});

describe('the built-in behaviors', () => {
  test('hold no Parameter node: Builtin has no such template, so a saved one draws the removed type card', () => {
    expect(getBehavior('parameter')).toBeUndefined();
    for (const key of ['code', 'data-export', 'data-pool', 'data-summary', 'vega', 'simple-vis', 'autk-grammar',
      'edit-features', 'note']) {
      expect([key, getBehavior(key) !== undefined]).toEqual([key, true]);
    }
  });

  test('hold no Spatial Join of its own: the join is a code node, of the code behavior', () => {
    expect(getBehavior('spatial-join')).toBeUndefined();
  });
});

describe('a template with several input ports', () => {
  afterEach(() => clearPackageNodes());

  test('has one fixed circle per port, in order down the left edge, beside its output', () => {
    // The Spatial Join's ports, as packages/curio.builtin@1/manifest.json declares them.
    const join = {
      ...FIXTURE_PACK.templates[0],
      id: 'ai.example.foo/two-ports@1',
      templateId: 'two-ports',
      behavior: 'code',
      inputPorts: [
        { types: ['GEODATAFRAME'], cardinality: '1' },
        { types: ['GEODATAFRAME'], cardinality: '1' },
      ],
      outputPorts: [{ types: ['GEODATAFRAME'], cardinality: '1' }],
    };
    const [descriptor] = registerPackageTemplates([{ ...FIXTURE_PACK, templates: [join] }]);
    expect(descriptor.adapter.handles.map((h) => [h.id, h.type, h.position, h.style?.top])).toEqual([
      ['in', 'target', Position.Left, `${100 / 3}%`],
      ['in_1', 'target', Position.Left, `${200 / 3}%`],
      ['out', 'source', Position.Right, undefined],
    ]);
  });

  test('of one port that takes many edges keeps its one circle: it grows them as edges come', () => {
    const many = {
      ...FIXTURE_PACK.templates[0],
      id: 'ai.example.foo/many@1',
      templateId: 'many',
      inputPorts: [{ types: ['DATAFRAME'], cardinality: '[1,n]' }],
      outputPorts: [{ types: ['DATAFRAME'], cardinality: '1' }],
    };
    const [descriptor] = registerPackageTemplates([{ ...FIXTURE_PACK, templates: [many] }]);
    expect(descriptor.adapter.handles.map((h) => h.id)).toEqual(['in', 'out']);
  });
});

describe('backendHandler dispatch key (memo dev/91 commit 5)', () => {
  afterEach(() => clearPackageNodes());

  const backendPack = {
    ...FIXTURE_PACK,
    packageId: 'ai.agent.wordcount',
    dirName: 'ai.agent.wordcount@1',
    permissions: ['server-code'],
    templates: [
      {
        ...FIXTURE_PACK.templates[0],
        id: 'ai.agent.wordcount/word-count-kind@1',
        templateId: 'word-count-kind',
        label: 'Word count',
        behavior: 'code',
        backendHandler: 'word-count',
      },
    ],
  };

  test('the descriptor carries backendHandler — registry-driven dispatch, no literals', () => {
    const [kind] = registerPackageTemplates([backendPack]);
    expect(kind.backendHandler).toBe('word-count');
    expect(kind.package?.packageId).toBe('ai.agent.wordcount');
  });

  test('templates without the field register without it (ordinary execution)', () => {
    const [dl] = registerPackageTemplates([FIXTURE_PACK]);
    expect(dl.backendHandler).toBeUndefined();
  });
});

describe('opensOnControls: a node whose Widgets tab shows only its controls, and opens there', () => {
  afterEach(() => clearPackageNodes());

  test('the descriptor carries the flag its template declares, and a template without it registers without it', () => {
    const loader = { ...FIXTURE_PACK.templates[0], opensOnControls: true };
    const [descriptor] = registerPackageTemplates([{ ...FIXTURE_PACK, templates: [loader] }]);
    expect(descriptor.opensOnControls).toBe(true);

    clearPackageNodes();
    const [dl] = registerPackageTemplates([FIXTURE_PACK]);
    expect(dl.opensOnControls).toBeUndefined();
  });
});

describe('removed: the types a package no longer has', () => {
  test('the registry gives what the package says of one, versioned or not, while it holds the package', () => {
    registerPackageTemplates([{
      ...FIXTURE_PACK,
      packageId: 'ai.example.foo',
      removed: [{ id: 'gone', message: 'Use the kept one.' }],
      templates: [{ ...FIXTURE_PACK.templates[0], id: 'ai.example.foo/kept@1', templateId: 'kept' }],
    }]);
    expect(removedTypeMessage('ai.example.foo/gone@1')).toBe('Use the kept one.');
    expect(removedTypeMessage('ai.example.foo/gone')).toBe('Use the kept one.');
    expect(removedTypeMessage('ai.example.foo/gone@2')).toBeUndefined();
    expect(removedTypeMessage('ai.example.foo/other@1')).toBeUndefined();
    expect(removedTypeMessage('ai.example.bar/gone@1')).toBeUndefined();

    clearPackageNodes();
    expect(removedTypeMessage('ai.example.foo/gone@1')).toBeUndefined();
  });
});
