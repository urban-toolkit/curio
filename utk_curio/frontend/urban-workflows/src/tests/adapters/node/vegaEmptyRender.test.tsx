import { renderHook, act } from '@testing-library/react';

/**
 * dev/136: compiling is not drawing.
 *
 * The owner's report — "Vega-Lite and Autark nodes render empty plots" — with
 * the mechanism: `applyGrammar` reported `success` whatever the view drew, so
 * a chart over zero rows (axes and nothing else) and a chart whose encoded
 * field is entirely null (an empty panel) both landed as a green *Done*, and
 * since dev/135 both were journaled as `ok` — telling the harness the node
 * was fine.
 */

let mockCounts: unknown = { rowsIn: 3, drawn: 3 };
const mockCompile = jest.fn(async () => mockCounts);
const mockToasts: Array<[string, string]> = [];

// The behavior reads its incoming edges to decide the empty state, which
// needs React Flow's store; this suite renders the hook bare.
// The node reads its input edge from the flow context (hook/useGrammarInputState);
// the real provider would load the whole node registry, vega included.
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ edges: [{ source: 'up', target: 'vega-1' }], nodeExecStatus: {} }),
}));
jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'up', target: 'vega-1' }] }));

// The redraw callback the behavior hands useVega, so a test can play a redraw.
let mockOnRedraw: ((counts: unknown) => void) | undefined;
jest.mock('../../../hook/useVega', () => ({
  useVega: (args: any) => {
    mockOnRedraw = args?.onRedraw;
    return { handleCompileGrammar: mockCompile };
  },
}));

jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({
    showToast: (message: string, kind: string) => {
      mockToasts.push([message, kind]);
    },
  }),
}));

import { useVegaBehavior } from '../../../adapters/node/vegaBehavior';

const SPEC = '{"mark": "bar"}';

async function applyWith(nextCounts: unknown) {
  mockCounts = nextCounts;
  mockToasts.length = 0;
  const setOutput = jest.fn();
  const data: any = { nodeId: 'vega-1', input: '', outputCallback: jest.fn() };
  const nodeState: any = { code: SPEC, setOutput, templateData: { code: SPEC } };
  let hook: any;
  await act(async () => {
    hook = renderHook(() => useVegaBehavior(data, nodeState)).result;
  });
  await act(async () => {
    await hook.current.applyGrammar(SPEC);
  });
  return setOutput.mock.calls.map((c) => c[0]);
}

describe('useVegaBehavior — an empty plot is a failed render', () => {
  test('a chart over zero rows is an ERROR that names the upstream', async () => {
    const outputs = await applyWith({ rowsIn: 0, drawn: 0 });
    expect(outputs[0].code).toBe('error');
    expect(outputs[0].content).toContain('0 rows arrived');
    expect(outputs[0].content).toContain('not at fault');
    expect(mockToasts[0][1]).toBe('error');
  });

  test('rows in and no mark drawn is an ERROR that blames the document', async () => {
    const outputs = await applyWith({ rowsIn: 12, drawn: 0 });
    expect(outputs[0].code).toBe('error');
    expect(outputs[0].content).toContain('12 rows arrived');
    expect(outputs[0].content).toContain('encoding');
  });

  test('a spec that could not be drawn names its own reason, not the generic one', async () => {
    const reason = 'This spec uses mark: "geoshape", but the incoming data has no geometry column.';
    const outputs = await applyWith({ rowsIn: 61, drawn: 0, explanation: reason });
    expect(outputs[0].code).toBe('error');
    expect(outputs[0].content).toBe(`rendered nothing: ${reason}`);
    expect(outputs[0].kind).toBe('empty-render:nothing-drawn');
  });

  test('a chart that drew marks is a success, exactly as before', async () => {
    const outputs = await applyWith({ rowsIn: 12, drawn: 12 });
    expect(outputs[0]).toEqual({ code: 'success', content: '', outputType: '' });
    expect(mockToasts).toHaveLength(0);
  });

  test('a chart that drew one of its inputs says which of the others has no rows', async () => {
    const outputs = await applyWith({ rowsIn: 12, drawn: 12, emptyRefs: ['input_0'], rowRefs: ['input_1'], layersRequested: 2, layersResolved: 2, layersDrawn: 1 });
    expect(outputs[0]).toEqual({ code: 'success', content: 'drew 1 of 2 layers: input_0 has no rows.', outputType: '' });
    expect(mockToasts).toHaveLength(0);
  });

  test('an uncountable render makes no claim and stays a success', async () => {
    // `countDrawnMarks` returns undefined when the scene graph cannot be read.
    const outputs = await applyWith({ rowsIn: 12, drawn: undefined });
    expect(outputs[0].code).toBe('success');
    const legacy = await applyWith(undefined);
    expect(legacy[0].code).toBe('success');
  });

  test('a redraw that drew the rows clears a zero-row verdict', async () => {
    // Run All compiled the chart before its rows arrived; they then reached
    // the compiled view, which drew them, and the node still said 0 rows.
    const setOutput = jest.fn();
    mockCounts = { rowsIn: 0, drawn: 0 };
    const data: any = { nodeId: 'vega-1', input: '', outputCallback: jest.fn() };
    let hook: any;
    await act(async () => {
      hook = renderHook(() =>
        useVegaBehavior(data, { code: SPEC, setOutput, templateData: { code: SPEC } } as any),
      ).result;
    });
    await act(async () => {
      await hook.current.applyGrammar(SPEC);
    });
    expect(setOutput.mock.calls[0][0].content).toContain('0 rows arrived');

    expect(typeof mockOnRedraw).toBe('function');
    act(() => mockOnRedraw!({ rowsIn: 40, drawn: 12 }));
    expect(setOutput.mock.calls[setOutput.mock.calls.length - 1][0]).toEqual({
      code: 'success', content: '', outputType: '',
    });
  });

  test('a redraw over zero rows is the same error a first draw gives', async () => {
    const setOutput = jest.fn();
    mockCounts = { rowsIn: 3, drawn: 3 };
    const data: any = { nodeId: 'vega-1', input: '', outputCallback: jest.fn() };
    await act(async () => {
      renderHook(() =>
        useVegaBehavior(data, { code: SPEC, setOutput, templateData: { code: SPEC } } as any),
      );
    });
    expect(typeof mockOnRedraw).toBe('function');
    act(() => mockOnRedraw!({ rowsIn: 0, drawn: 0 }));
    const last = setOutput.mock.calls[setOutput.mock.calls.length - 1][0];
    expect(last.code).toBe('error');
    expect(last.content).toContain('0 rows arrived');
    expect(last.kind).toBe('empty-render:no-input-rows');
  });

  // A chart set running to draw (UniversalNode, through the behavior's
  // setOutputCallbackOverride) owes that draw. Its own redraws say nothing
  // until the draw does: said first, they ended the node's step before the
  // draw compiled, and GrammarEditor, which compiles only a running node,
  // then compiled nothing (universalNodeChartRedraw.test.tsx).
  test('a redraw while the chart owes a draw says nothing, and the draw says what it drew', async () => {
    mockCounts = { rowsIn: 3, drawn: 3 };
    const setOutput = jest.fn();
    const data: any = { nodeId: 'vega-1', input: '', outputCallback: jest.fn() };
    let hook: any;
    await act(async () => {
      hook = renderHook(() =>
        useVegaBehavior(data, { code: SPEC, setOutput, templateData: { code: SPEC } } as any),
      ).result;
    });
    const said = () => setOutput.mock.calls.map((c) => c[0].code);

    act(() => hook.current.setOutputCallbackOverride({ code: 'exec', content: '' }));
    act(() => mockOnRedraw!({ rowsIn: 5, drawn: 5 }));
    expect(said()).toEqual(['exec']);

    await act(async () => {
      await hook.current.applyGrammar(SPEC);
    });
    expect(said()).toEqual(['exec', 'success']);

    // Drawn, the chart's redraws speak again.
    act(() => mockOnRedraw!({ rowsIn: 0, drawn: 0 }));
    expect(said()).toEqual(['exec', 'success', 'error']);
  });

  test('an outcome given another way, as a run skips the chart, ends the draw it owed', async () => {
    const setOutput = jest.fn();
    const data: any = { nodeId: 'vega-1', input: '', outputCallback: jest.fn() };
    const running = { code: SPEC, setOutput, templateData: { code: SPEC }, output: { code: 'exec', content: '' } };
    let hook: any;
    await act(async () => {
      hook = renderHook(({ nodeState }) => useVegaBehavior(data, nodeState as any), {
        initialProps: { nodeState: running },
      });
    });
    act(() => hook.result.current.setOutputCallbackOverride({ code: 'exec', content: '' }));

    // UniversalNode writes a skip to the node's state directly.
    await act(async () => {
      hook.rerender({ nodeState: { ...running, output: { code: 'error', content: 'skipped' } } });
    });
    act(() => mockOnRedraw!({ rowsIn: 5, drawn: 5 }));
    expect(setOutput.mock.calls[setOutput.mock.calls.length - 1][0].code).toBe('success');
  });

  test('a compile failure is still reported as its own error', async () => {
    mockCounts = { rowsIn: 1, drawn: 1 };
    mockCompile.mockRejectedValueOnce(new Error('outputs is not a valid input type'));
    const setOutput = jest.fn();
    const data: any = { nodeId: 'vega-1', input: '', outputCallback: jest.fn() };
    let hook: any;
    await act(async () => {
      hook = renderHook(() =>
        useVegaBehavior(data, { code: SPEC, setOutput, templateData: { code: SPEC } } as any),
      ).result;
    });
    await act(async () => {
      await hook.current.applyGrammar(SPEC);
    });
    expect(setOutput.mock.calls[0][0]).toEqual({
      code: 'error',
      content: 'outputs is not a valid input type',
      outputType: '',
    });
  });
});
