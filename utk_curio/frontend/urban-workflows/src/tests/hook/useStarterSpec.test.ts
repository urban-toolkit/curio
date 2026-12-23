/**
 * How every grammar node fills an empty editor from its input: the Vega-Lite
 * node's rules, shared with the Autark node.
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { useStarterSpec } from "../../hook/useStarterSpec";
import type { GrammarInput } from "../../utils/grammarInput";

const INPUT = { dataType: "dataframe", data: { a: [1] } };
const READ: GrammarInput = { frames: [] };
const STARTER = '{"mark": "bar"}';

type Props = { input?: unknown; buffer?: string; written?: string; enabled?: boolean };

function setup(
  initial: Props = {},
  read: jest.Mock = jest.fn().mockResolvedValue(READ),
  choose: jest.Mock = jest.fn().mockReturnValue(STARTER),
) {
  const hook = renderHook(
    (props: Props) =>
      useStarterSpec({
        input: props.input, buffer: props.buffer, written: props.written, enabled: props.enabled, read, choose,
      }),
    { initialProps: initial },
  );
  return { ...hook, read, choose };
}

describe("useStarterSpec", () => {
  test("an edge alone carries no schema: nothing until an input arrives", async () => {
    const { result, read } = setup({ input: "" });
    await act(async () => {});
    expect(read).not.toHaveBeenCalled();
    expect(result.current.starter).toBeUndefined();
  });

  test("fills an empty editor once an input arrives", async () => {
    const { result, read } = setup({ input: INPUT, buffer: "" });
    await waitFor(() => expect(result.current.starter).toBe(STARTER));
    expect(read).toHaveBeenCalledWith(INPUT);
  });

  test("never over text the user has typed", async () => {
    const { result, read } = setup({ input: INPUT, buffer: '{"mark": "line"}' });
    await act(async () => {});
    expect(read).not.toHaveBeenCalled();
    expect(result.current.starter).toBeUndefined();
  });

  test("once per node: a later input does not fill again", async () => {
    const { result, rerender, read } = setup({ input: INPUT, buffer: "" });
    await waitFor(() => expect(result.current.starter).toBeDefined());
    rerender({ input: { ...INPUT }, buffer: "" });
    await act(async () => {});
    expect(read).toHaveBeenCalledTimes(1);
  });

  test("steps aside for a document written in from outside", async () => {
    const { result, rerender } = setup({ input: INPUT, buffer: "" });
    await waitFor(() => expect(result.current.starter).toBeDefined());
    rerender({ input: INPUT, buffer: "", written: '{"mark": "area"}' });
    expect(result.current.starter).toBeUndefined();
  });

  test("a ladder with nothing to offer leaves the editor empty", async () => {
    const { result } = setup({ input: INPUT, buffer: "" }, undefined, jest.fn(() => null));
    await act(async () => {});
    expect(result.current.starter).toBeUndefined();
  });
});

// A run that reaches the node meanwhile waits for the starter (NodeEditor).
describe("a starter is being chosen", () => {
  test("from the render its input lands in until the editor holds it", async () => {
    const { result, rerender } = setup({ input: "", buffer: "{}" });
    expect(result.current).toEqual({ starter: undefined, choosing: false });

    rerender({ input: INPUT, buffer: "{}" });
    expect(result.current).toEqual({ starter: undefined, choosing: true });

    await waitFor(() => expect(result.current.starter).toBe(STARTER));
    expect(result.current.choosing).toBe(true);

    rerender({ input: INPUT, buffer: STARTER });
    expect(result.current.choosing).toBe(false);
    // Emptied by hand after that, the editor waits for nothing.
    rerender({ input: INPUT, buffer: "" });
    expect(result.current.choosing).toBe(false);
  });

  const NONE_IS_CHOSEN: Array<[string, Props]> = [
    ["has no input", { input: "", buffer: "" }],
    ["holds a document written from outside", { input: INPUT, buffer: "", written: '{"mark": "area"}' }],
    ["holds what somebody typed", { input: INPUT, buffer: '{"mark": "line"}' }],
    ["opens with its package's starter", { input: INPUT, buffer: "", enabled: false }],
  ];
  test.each(NONE_IS_CHOSEN)("never for a node that %s", async (_what, props) => {
    const { result } = setup(props);
    expect(result.current.choosing).toBe(false);
    await act(async () => {});
    expect(result.current.choosing).toBe(false);
  });

  const GIVES_NONE: Array<[string, () => Promise<GrammarInput>, () => string | null]> = [
    ["has no starter", async () => READ, () => null],
    ["cannot be read", async () => { throw new Error("gone"); }, () => STARTER],
  ];
  test.each(GIVES_NONE)("until its input is found to be one that %s, and again for the next", async (_what, read, choose) => {
    const { result, rerender } = setup({ input: INPUT, buffer: "" }, jest.fn(read), jest.fn(choose));
    expect(result.current.choosing).toBe(true);
    await waitFor(() => expect(result.current.choosing).toBe(false));
    expect(result.current.starter).toBeUndefined();

    rerender({ input: { ...INPUT }, buffer: "" });
    expect(result.current.choosing).toBe(true);
    await waitFor(() => expect(result.current.choosing).toBe(false));
  });

  test("not without end for an output that gives none, its reference made anew on every render", async () => {
    const read = jest.fn().mockResolvedValue(READ);
    const { result } = renderHook(() =>
      useStarterSpec({
        input: { path: "art-1", dataType: "dataframe" }, buffer: "", written: undefined, read, choose: () => null,
      }),
    );
    for (let round = 0; round < 20; round++) await act(async () => {});
    expect(result.current).toEqual({ starter: undefined, choosing: false });
    expect(read.mock.calls.length).toBeLessThan(3);
  });
});
