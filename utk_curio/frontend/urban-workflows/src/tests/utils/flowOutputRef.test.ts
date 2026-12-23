import {
  flowOutputRefFromRaw,
  normalizeFlowInput,
  executionInputRef,
  sandboxArtifactId,
  storedInputRef,
} from '../../utils/flowOutputRef';

describe('flowOutputRefFromRaw', () => {
  test('prefers dataset parquet and includes dataType', () => {
    const ref = flowOutputRefFromRaw('node-1', {
      path: 'artifact-id',
      dataType: 'dataframe',
      dataset: '1234_abcd_output.parquet',
    });
    expect(ref).toEqual({
      node_id: 'node-1',
      filename: '1234_abcd_output.parquet',
      data_type: 'dataframe',
    });
  });

  test("a Python node's saved table is named by its artifact", () => {
    // A run writes no other file: the reply names the artifact alone.
    expect(flowOutputRefFromRaw('py-node', {
      path: '1782498496720_ef610da8',
      dataType: 'dataframe',
    })).toEqual({
      node_id: 'py-node',
      filename: '1782498496720_ef610da8',
      data_type: 'dataframe',
    });
  });

  test("a JavaScript node's saved table is named by the frame artifact it stores", () => {
    // Its value is JSON in the store; `dataset` is the table stored once more as a frame.
    expect(flowOutputRefFromRaw('js-node', {
      path: '1782498496720_ef610da8',
      dataType: 'list',
      dataset: '1782498496721_0a1b2c3d',
    })).toEqual({
      node_id: 'js-node',
      filename: '1782498496721_0a1b2c3d',
      data_type: 'list',
    });
  });

  test('includes tuple outputs bundle with dataType', () => {
    expect(flowOutputRefFromRaw('utci-node', {
      path: '1780604607968_abc',
      dataType: 'outputs',
    })).toEqual({
      node_id: 'utci-node',
      filename: '1780604607968_abc',
      data_type: 'outputs',
    });
  });

  test('falls back to path with dataType for raster', () => {
    const ref = flowOutputRefFromRaw('node-2', {
      path: '1780602628735_abc',
      dataType: 'raster',
    });
    expect(ref).toEqual({
      node_id: 'node-2',
      filename: '1780602628735_abc',
      data_type: 'raster',
    });
  });
});

describe('normalizeFlowInput', () => {
  test('maps sandbox output and persisted filename refs', () => {
    expect(normalizeFlowInput({
      path: 'LY89307895198_077f721c',
      dataType: 'dataframe',
      dataset: '1780437932988_abc_output.parquet',
    })).toEqual({
      path: 'LY89307895198_077f721c',
      dataType: 'dataframe',
      dataset: '1780437932988_abc_output.parquet',
    });

    expect(normalizeFlowInput('artifact_id')).toEqual({ path: 'artifact_id' });
    expect(normalizeFlowInput('')).toBe('');
  });

  test('returns a fresh object on each call', () => {
    const raw = { path: 'a', dataType: 'dataframe' };
    const first = normalizeFlowInput(raw);
    const second = normalizeFlowInput(raw);
    expect(first).not.toBe(raw);
    expect(second).not.toBe(first);
  });

  test('keeps rows that travel inline, even when they name their artifact', () => {
    // A Data Pool emits its fetched envelope (filename included) with the
    // `interacted` flags set. Reduced to a reference, every chart it feeds
    // re-fetched the original rows and never saw a selection.
    const poolOut = {
      dataType: 'dataframe',
      data: { label: ['a', 'b'], interacted: { 0: '0', 1: '1' } },
      schema: { label: 'object' },
      filename: 'art_1',
    };
    const normalized = normalizeFlowInput(poolOut);
    expect(normalized).toEqual(poolOut);
    expect(normalized).not.toBe(poolOut);
  });

  test('a payload with a path is still a reference', () => {
    expect(normalizeFlowInput({ path: 'art_1', dataType: 'dataframe', data: { a: [1] } }))
      .toEqual({ path: 'art_1', dataType: 'dataframe' });
  });

  test('passes through bundles of several inputs without artifact paths', () => {
    const bundle = {
      dataType: 'outputs',
      data: [{ path: 'a', dataType: 'dataframe' }, { path: 'b', dataType: 'dataframe' }],
    };
    const normalized = normalizeFlowInput(bundle);
    expect(normalized).toEqual(bundle);
    expect(normalized).not.toBe(bundle);
  });
});

describe('sandboxArtifactId', () => {
  test('prefers DuckDB path over catalog dataset parquet for /get', () => {
    expect(sandboxArtifactId({
      path: 'LY89307895198_077f721c',
      dataType: 'dataframe',
      dataset: '1780437932988_443646f8_output.parquet',
    })).toBe('LY89307895198_077f721c');
  });

  test('accepts bare path string and persisted filename', () => {
    expect(sandboxArtifactId('artifact_id')).toBe('artifact_id');
    expect(sandboxArtifactId({ filename: 'artifact_id' })).toBe('artifact_id');
  });

  test('falls back to dataset when path is missing', () => {
    expect(sandboxArtifactId({
      dataset: '1780437932988_443646f8_output.parquet',
      dataType: 'dataframe',
    })).toBe('1780437932988_443646f8_output.parquet');
  });
});

describe('executionInputRef', () => {
  test('sends a code node only the reference an inline payload names', () => {
    expect(executionInputRef({
      dataType: 'dataframe',
      data: { label: ['a'] },
      schema: {},
      filename: 'art_1',
    })).toEqual({ dataType: 'dataframe', filename: 'art_1' });
  });

  test('leaves references, bundles of several inputs and unnamed inline rows alone', () => {
    const ref = { path: 'art_1', dataType: 'dataframe' };
    expect(executionInputRef(ref)).toBe(ref);
    const bundle = { dataType: 'outputs', data: [{ path: 'a', dataType: 'dataframe' }] };
    expect(executionInputRef(bundle)).toBe(bundle);
    const inline = { dataType: 'geodataframe', data: { type: 'FeatureCollection', features: [] } };
    expect(executionInputRef(inline)).toBe(inline);
    expect(executionInputRef('')).toBe('');
  });
});

describe('storedInputRef', () => {
  const STORED = { path: 'art_1', dataType: 'dataframe' };
  const NAMED = { dataType: 'dataframe', data: { label: ['a'] }, filename: 'art_2' };
  const INLINE = { dataType: 'geodataframe', data: { type: 'FeatureCollection', features: [] } };

  test('names what a step read: a stored output, each of several, or no input', () => {
    expect(storedInputRef(STORED)).toEqual(STORED);
    expect(storedInputRef(NAMED)).toEqual({ dataType: 'dataframe', filename: 'art_2' });
    expect(storedInputRef({ dataType: 'outputs', data: [STORED, NAMED] })).toEqual({
      dataType: 'outputs', data: [STORED, { dataType: 'dataframe', filename: 'art_2' }],
    });
    expect(storedInputRef('')).toBe('');
    expect(storedInputRef(undefined)).toBe('');
  });

  test('is null for rows no stored output has, alone or as one of several', () => {
    expect(storedInputRef(INLINE)).toBeNull();
    expect(storedInputRef({ dataType: 'outputs', data: [STORED, INLINE] })).toBeNull();
  });
});
