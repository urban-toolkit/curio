import { NodeType, SupportedType } from '../../constants';
import {
  registerNode,
  getNodeDescriptor,
  getAllNodeTypes,
  getPaletteNodeTypes,
  clearPackageNodes,
} from '../../registry/nodeRegistry';
import { NodeDescriptor, NodeBehaviorHook } from '../../registry/types';
import { faCircle } from '@fortawesome/free-solid-svg-icons';
import { Position } from 'reactflow';

const noopBehavior: NodeBehaviorHook = () => ({});

function makeDescriptor(overrides: Partial<NodeDescriptor> = {}): NodeDescriptor {
  return {
    id: NodeType.DATA_LOADING,
    category: 'data',
    label: 'Test Node',
    icon: faCircle,
    inputPorts: [],
    outputPorts: [{ types: [SupportedType.DATAFRAME] }],
    editor: 'code',
    inPalette: true,
    paletteOrder: 1,
    description: 'A test node',
    hasCode: true,
    hasWidgets: false,
    hasGrammar: false,
    adapter: {
      handles: [{ id: 'out', type: 'source', position: Position.Right }],
      editor: { code: true, grammar: false, widgets: false },
      container: {},
      useNodeBehavior: noopBehavior,
    },
    ...overrides,
  };
}

describe('nodeRegistry', () => {
  describe('registerNode + getNodeDescriptor', () => {
    test('registers and retrieves a descriptor by NodeType', () => {
      const desc = makeDescriptor({ id: NodeType.DATA_LOADING });
      registerNode(desc);

      const result = getNodeDescriptor(NodeType.DATA_LOADING);
      expect(result).toBe(desc);
      expect(result.id).toBe(NodeType.DATA_LOADING);
      expect(result.label).toBe('Test Node');
    });

    test('throws for unregistered NodeTemplateId', () => {
      expect(() => getNodeDescriptor('NONEXISTENT' as NodeType)).toThrow(
        /No descriptor registered for NodeTemplateId/,
      );
    });

    test('registers and retrieves a descriptor by canonical package id', () => {
      const canonical = 'curio.weather/utci-compute@1';
      const desc = makeDescriptor({
        id: canonical,
        source: 'package',
        package: { packageId: 'curio.weather', major: 1, version: '1.0.0' },
        label: 'UTCI from raster + weather',
      });
      registerNode(desc);

      const result = getNodeDescriptor(canonical);
      expect(result).toBe(desc);
      expect(result.source).toBe('package');
      expect(result.package?.packageId).toBe('curio.weather');
    });

    test('silently overwrites same-version re-registration (refresh-loop case)', () => {
      const warnSpy = jest.spyOn(console, 'warn').mockImplementation();

      const first = makeDescriptor({ id: NodeType.DATA_POOL, label: 'First' });
      const second = makeDescriptor({ id: NodeType.DATA_POOL, label: 'Second' });

      registerNode(first);
      registerNode(second);

      expect(warnSpy).not.toHaveBeenCalled();
      expect(getNodeDescriptor(NodeType.DATA_POOL).label).toBe('Second');

      warnSpy.mockRestore();
    });

    test('warns when an existing descriptor is overwritten by a different package version', () => {
      const warnSpy = jest.spyOn(console, 'warn').mockImplementation();

      const canonical = 'zz.test.warn-on-overwrite/k1@1';
      const first = makeDescriptor({
        id: canonical,
        label: 'v1',
        source: 'package',
        package: { packageId: 'zz.test.warn-on-overwrite', major: 1, version: '1.0.0' },
      });
      const second = makeDescriptor({
        id: canonical,
        label: 'v2',
        source: 'package',
        package: { packageId: 'zz.test.warn-on-overwrite', major: 1, version: '1.1.0' },
      });

      registerNode(first);
      registerNode(second);

      expect(warnSpy).toHaveBeenCalledWith(
        expect.stringContaining(canonical),
      );
      expect(getNodeDescriptor(canonical).label).toBe('v2');

      warnSpy.mockRestore();
    });
  });

  describe('clearPackageNodes', () => {
    test('removes every source===package descriptor and keeps built-ins', () => {
      const packageId = 'zz.test.clear-package/k1@1';
      registerNode(
        makeDescriptor({
          id: packageId,
          source: 'package',
          package: {
            packageId: 'zz.test.clear-package',
            major: 1,
            version: '1.0.0',
          },
          label: 'Ephemeral package template',
        }),
      );

      expect(getNodeDescriptor(packageId).source).toBe('package');
      expect(getAllNodeTypes().filter((d) => d.source === 'package').length).toBeGreaterThanOrEqual(1);

      clearPackageNodes();

      expect(getAllNodeTypes().filter((d) => d.source === 'package')).toEqual([]);
      expect(() => getNodeDescriptor(packageId)).toThrow();
      expect(getNodeDescriptor(NodeType.DATA_LOADING)).toBeDefined();
    });
  });

  describe('getAllNodeTypes', () => {
    test('returns all registered descriptors', () => {
      const all = getAllNodeTypes();
      expect(all.length).toBeGreaterThanOrEqual(1);
      expect(all.every((d) => d.id !== undefined)).toBe(true);
    });
  });

  describe('getPaletteNodeTypes', () => {
    test('returns only inPalette descriptors sorted by paletteOrder', () => {
      registerNode(makeDescriptor({
        id: NodeType.PYTHON_COMPUTATION,
        inPalette: true,
        paletteOrder: 99,
        label: 'Z-Last',
      }));
      registerNode(makeDescriptor({
        id: NodeType.VIS_SIMPLE,
        inPalette: false,
        label: 'Hidden',
      }));

      const palette = getPaletteNodeTypes();
      expect(palette.every((d) => d.inPalette)).toBe(true);
      expect(palette.find((d) => d.id === NodeType.VIS_SIMPLE)).toBeUndefined();

      for (let i = 1; i < palette.length; i++) {
        expect((palette[i - 1].paletteOrder ?? 999))
          .toBeLessThanOrEqual(palette[i].paletteOrder ?? 999);
      }
    });
  });
});
