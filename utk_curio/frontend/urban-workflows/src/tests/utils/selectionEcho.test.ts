import { echoedCircles, isSelectionEcho, markSelectionEcho, onCircle, selectionEchoSource } from '../../utils/selectionEcho';
import { normalizeFlowInput } from '../../utils/flowOutputRef';

describe('selectionEcho', () => {
  test('marks an input and reads the mark back', () => {
    const input = { dataType: 'dataframe', data: { a: [1] } };
    expect(isSelectionEcho(input)).toBe(false);
    expect(markSelectionEcho(input)).toBe(input);
    expect(isSelectionEcho(input)).toBe(true);
  });

  test('is never written into a request or a saved project', () => {
    const input = markSelectionEcho({ dataType: 'dataframe', data: { a: [1] } });
    expect(JSON.parse(JSON.stringify(input))).toEqual({ dataType: 'dataframe', data: { a: [1] } });
  });

  test('a fresh delivery starts unmarked', () => {
    // The flow provider tags what it delivers, not the output it caches, so a
    // chart connected later draws the cached rows like any new input.
    const cached = { dataType: 'dataframe', data: { a: [1] } };
    const delivered = markSelectionEcho(normalizeFlowInput(cached) as object);
    expect(isSelectionEcho(delivered)).toBe(true);
    expect(isSelectionEcho(cached)).toBe(false);
  });

  test('names the node whose selection it is, through a delivery too', () => {
    const delivered = markSelectionEcho(normalizeFlowInput({ dataType: 'dataframe', data: { a: [1] } }) as object, 'plot-1');
    expect(selectionEchoSource(delivered)).toBe('plot-1');
    expect(selectionEchoSource({ ...delivered })).toBe('plot-1');
    expect(selectionEchoSource(markSelectionEcho({ a: 1 }))).toBeUndefined();
    expect(JSON.parse(JSON.stringify(delivered))).toEqual({ dataType: 'dataframe', data: { a: [1] } });
  });

  test('anything that is not an object is not an echo', () => {
    expect(isSelectionEcho('')).toBe(false);
    expect(isSelectionEcho(null)).toBe(false);
    expect(isSelectionEcho(undefined)).toBe(false);
  });
});

describe('echoedCircles (#662)', () => {
  const frame = () => ({ dataType: 'dataframe', data: { a: [1] } });
  const bundle = (...data: unknown[]) => ({ dataType: 'outputs', data });

  test('one input that is an echo is circle 0, whatever came before', () => {
    expect(echoedCircles(markSelectionEcho(frame()), undefined)).toEqual([0]);
    expect(echoedCircles(frame(), frame())).toEqual([]);
  });

  test('the echo of a Data Pool that hands on several tables is each of them, one circle a table', () => {
    expect(echoedCircles(markSelectionEcho(bundle(frame(), frame())), undefined)).toEqual([0, 1]);
  });

  test('several inputs: each circle that changed, when every one is an echo', () => {
    const first = frame();
    const second = frame();
    const before = bundle(first, second);
    expect(echoedCircles(bundle(first, markSelectionEcho(frame())), before)).toEqual([1]);
    expect(echoedCircles(bundle(markSelectionEcho(frame()), second), before)).toEqual([0]);
    // A selection that reached two pools, back on both inputs in one delivery.
    expect(echoedCircles(bundle(markSelectionEcho(frame()), markSelectionEcho(frame())), before)).toEqual([0, 1]);
  });

  test('new data on a circle, beside an echo too, a different count, or nothing before is not an echo', () => {
    const first = frame();
    const second = frame();
    const before = bundle(first, second);
    expect(echoedCircles(bundle(first, frame()), before)).toEqual([]);
    expect(echoedCircles(bundle(markSelectionEcho(frame()), frame()), before)).toEqual([]);
    expect(echoedCircles(bundle(first, second, markSelectionEcho(frame())), before)).toEqual([]);
    expect(echoedCircles(bundle(first, markSelectionEcho(frame())), undefined)).toEqual([]);
    expect(echoedCircles(before, before)).toEqual([]);
  });

  test('an echo left alone as another input is taken off is not one, and the next selection on it is', () => {
    const left = markSelectionEcho(frame());
    expect(echoedCircles(left, bundle(left, frame()))).toEqual([]);
    expect(echoedCircles(markSelectionEcho(frame()), left)).toEqual([0]);
    // Nor is one that brings another number of tables than the node had.
    expect(echoedCircles(markSelectionEcho(bundle(frame(), frame())), frame())).toEqual([]);
  });

  test('a circle holds the one input whole, or its table of a bundle', () => {
    const first = frame();
    const second = frame();
    expect(onCircle(first, 0)).toBe(first);
    expect(onCircle(bundle(first, second), 1)).toBe(second);
  });

  test('names the node whose selection it is on whichever input it comes back, when it is one node\'s', () => {
    const first = frame();
    const second = frame();
    const before = bundle(first, second);
    const of = (nodeId: string) => markSelectionEcho(frame(), nodeId);
    expect(selectionEchoSource(bundle(first, of('plot-1')), before)).toBe('plot-1');
    expect(selectionEchoSource(bundle(of('plot-1'), of('plot-1')), before)).toBe('plot-1');
    expect(selectionEchoSource(bundle(of('plot-1'), of('map-1')), before)).toBeUndefined();
    expect(selectionEchoSource(bundle(of('plot-1'), frame()), before)).toBeUndefined();
  });
});
