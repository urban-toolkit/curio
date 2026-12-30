import {
  flowOutputRefFromRaw,
  normalizeFlowInput,
  executionInputRef,
  outputOfTabs,
  sandboxArtifactId,
  storedInputRef,
  tabsAlone,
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

  test("keeps the several inputs a Data Pool names, beside a reference as beside rows", () => {
    const gathered = [{ path: 'a', dataType: 'dataframe' }, { path: 'b', dataType: 'raster' }];
    const reference = { path: 'b', dataType: 'raster', filename: 'b', gathered };
    expect(normalizeFlowInput(reference)).toEqual({ path: 'b', dataType: 'raster', gathered });
    const rows = { dataType: 'dataframe', data: { label: ['a'] }, filename: 'a', gathered };
    expect(normalizeFlowInput(rows)).toEqual(rows);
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

  const NORTH = { path: 'art_1', dataType: 'dataframe' };
  const RUN = { path: 'art_2', dataType: 'dict' };
  const OTHER = { path: 'art_3', dataType: 'dataframe' };
  const several = (...data: unknown[]) => ({ dataType: 'outputs', data });
  // One tab, which names the artifact it was read from.
  const TAB = { dataType: 'dataframe', data: { label: ['a'], interacted: ['0'] }, filename: 'art_1' };

  test.each([
    ['of several tabs', { ...several(TAB, { dataType: 'raster', data: 'dem.tif', artifact: 'art_2', part: 0 }), gathered: [NORTH, RUN] }],
    ['of one tab', { ...TAB, gathered: [NORTH, RUN] }],
    ['of none', { ...several(), gathered: [NORTH, RUN] }],
  ])('sends the several inputs a Data Pool %s names, in place of its tabs', (_tabs, pool) => {
    expect(executionInputRef(pool)).toEqual(several(NORTH, RUN));
    // On one circle of a node's, and on one of a view's that this node reads: there alone.
    const circles = executionInputRef(several(pool, OTHER)) as { data: unknown[] };
    expect(circles).toEqual(several(several(NORTH, RUN), OTHER));
    expect(circles.data[1]).toBe(OTHER);
    expect(executionInputRef(several(OTHER, several(pool, OTHER)))).toEqual(several(OTHER, several(several(NORTH, RUN), OTHER)));
  });

  test('gives back the same object for a bundle that holds no pool, what a view gathers on one circle in it', () => {
    const bundle = several(several(NORTH, RUN), OTHER);
    expect(executionInputRef(bundle)).toBe(bundle);
  });

  test('sends the inputs of a Data Pool, on a circle of its own or a view\'s, as those whose tabs a node goes by, by how it reads them', () => {
    const byTabs = (...data: unknown[]) => ({ dataType: 'tabs', data });
    const ofOne = (...data: unknown[]) => ({ dataType: 'tab', data });
    const LIST = { path: 'art_5', dataType: 'list' };
    const pool = { ...several(TAB, OTHER), gathered: [NORTH, RUN] };
    const ofTables = { ...several(TAB, OTHER), gathered: [NORTH, OTHER] };
    // The one table a pool of one tuple shows, which is not all the tuple holds.
    const TUPLE = { path: 'art_1', dataType: 'outputs' };
    const ofATuple = { ...TAB, tabsOf: TUPLE };
    const ofAList = { ...TAB, tabsOf: LIST };
    // A table with no rows, which stands before the one tab.
    const EMPTY = { dataType: 'dataframe', data: { station: [] as string[] } };
    const afterEmpty = { ...OTHER, noRows: [{ at: 0, tab: EMPTY }] };
    // Each, as a node gets them in a list, each as an input of its own, or the one the pool shows.
    for (const [held, counted, each, one] of [
      [pool, byTabs(NORTH, RUN), byTabs(NORTH, RUN), ofOne(NORTH, RUN)],
      [{ ...TAB, gathered: [NORTH, RUN] }, byTabs(NORTH, RUN), byTabs(NORTH, RUN), ofOne(NORTH, RUN)],
      // Inputs of one table each count as the pool does.
      [ofTables, several(NORTH, OTHER), several(NORTH, OTHER), ofOne(NORTH, OTHER)],
      [several(several(pool, NORTH), OTHER), several(several(byTabs(NORTH, RUN), NORTH), OTHER), several(several(byTabs(NORTH, RUN), NORTH), OTHER),
        several(several(ofOne(NORTH, RUN), NORTH), OTHER)],
      // A tuple's places are its own; in a list the pool makes no tab of a value.
      [ofATuple, TUPLE, byTabs(TUPLE), ofOne(TUPLE)],
      [ofAList, byTabs(LIST), byTabs(LIST), ofOne(LIST)],
      [several(ofAList, OTHER), several(byTabs(LIST), OTHER), several(byTabs(LIST), OTHER), several(ofOne(LIST), OTHER)],
      // The tabs themselves of a pool whose inputs no stored output holds, those with no rows in their places, and any
      // other input, are sent as they were.
      [several(TAB, OTHER), several(TAB, OTHER), several(TAB, OTHER), several(TAB, OTHER)],
      [afterEmpty, several(EMPTY, OTHER), several(EMPTY, OTHER), OTHER],
      ...[TAB, NORTH, several(NORTH, TAB), ''].map((input) => [input, ...Array(3).fill(input === TAB ? { dataType: 'dataframe', filename: 'art_1' } : input)]),
    ]) {
      expect([counted, each, one]).toEqual((['counted', 'each', 'one'] as const).map((how) => executionInputRef(tabsAlone(held, how))));
    }
    expect(executionInputRef(afterEmpty)).toEqual(OTHER);
    expect(executionInputRef(several(afterEmpty, NORTH))).toEqual(several(OTHER, NORTH));
    // What a Python node is sent of them is as ever, on a circle of its own or one of several.
    const ofADict = { ...RUN, tabsOf: RUN };
    expect(executionInputRef(pool)).toEqual(several(NORTH, RUN));
    expect(executionInputRef(ofATuple)).toEqual({ dataType: 'dataframe', filename: 'art_1' });
    expect(executionInputRef(ofADict)).toEqual(RUN);
    expect(executionInputRef(several(ofATuple, ofADict))).toEqual(several(TAB, RUN));
  });

  test('a Data Pool names the one output it shows when that may hold several tables, by its type or by what was read', () => {
    const LIST = { path: 'art_5', dataType: 'list' };
    expect(outputOfTabs(LIST, 'list')).toEqual(LIST);
    // A second pool names the first's.
    expect(outputOfTabs({ ...TAB, tabsOf: LIST }, 'dataframe')).toEqual(LIST);
    expect(outputOfTabs({ path: 'art_5' }, 'outputs')).toEqual({ path: 'art_5' });
    for (const [one, read] of [[NORTH, 'dataframe'], [{ path: 'art_4' }, 'raster'], [{ path: 'art_1' }, 'dataframe'], [several(NORTH, RUN), 'dataframe']]) {
      expect(outputOfTabs(one, read)).toBeUndefined();
    }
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

  test('names each of the inputs a Data Pool or a view gathers on one circle, in its place', () => {
    const inputs = { dataType: 'outputs', data: [STORED, { path: 'art_3', dataType: 'dict' }] };
    const pool = { dataType: 'outputs', data: [NAMED, INLINE], gathered: inputs.data };
    const named = { dataType: 'outputs', data: [inputs, STORED] };
    expect(storedInputRef({ dataType: 'outputs', data: [pool, STORED] })).toEqual(named);
    expect(storedInputRef(named)).toEqual(named);
    expect(storedInputRef({ dataType: 'outputs', data: [{ dataType: 'outputs', data: [STORED, INLINE] }, STORED] })).toBeNull();
    // Those a node goes by the tabs of, or by the one tab, too: a run of it is told by them.
    for (const dataType of ['tabs', 'tab']) expect(storedInputRef({ ...inputs, dataType })).toEqual({ ...inputs, dataType });
  });
});
