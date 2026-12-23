/** Which inputs a load brought: each value it hands down, and a bundle of nothing else. */
import { isRestoredInput, markRestored, unmarkedCopy } from "../../utils/restoredInput";

const frame = (path: string) => ({ path, dataType: "dataframe" });
const brought = (path: string) => {
  const input = frame(path);
  markRestored(input);
  return input;
};
const bundle = (...data: unknown[]) => ({ dataType: "outputs", data });

describe("an input a load brought", () => {
  test("is told from one that arrived otherwise, though they say the same", () => {
    expect(isRestoredInput(brought("art_a"))).toBe(true);
    expect(isRestoredInput(frame("art_a"))).toBe(false);
  });

  test("keeps no trace in what is saved or sent, and its copy is another value", () => {
    const input = brought("art_a");

    expect(JSON.stringify(input)).toBe(JSON.stringify(frame("art_a")));
    expect(Object.getOwnPropertySymbols(input)).toEqual([]);
    expect(isRestoredInput({ ...input })).toBe(false);
  });

  test("a bundle of several inputs is one only when a load brought them all", () => {
    expect(isRestoredInput(bundle(brought("art_a"), brought("art_b")))).toBe(true);
    expect(isRestoredInput(bundle(brought("art_a"), bundle(brought("art_b"))))).toBe(true);
    expect(isRestoredInput(bundle(brought("art_a"), frame("art_b")))).toBe(false);
    expect(isRestoredInput(bundle())).toBe(false);
  });

  test("a saved bundle a load brought whole is one, whatever it holds", () => {
    const tuple = bundle(frame("art_a"), frame("art_b"));
    markRestored(tuple);

    expect(isRestoredInput(tuple)).toBe(true);
  });

  test("an empty input is none, marked or not", () => {
    for (const empty of ["", null, undefined, 0]) {
      expect(() => markRestored(empty)).not.toThrow();
      expect(isRestoredInput(empty)).toBe(false);
    }
  });
});

describe("the copy for a node somebody wires to it", () => {
  test("says the same, and no load brought it", () => {
    const whole = bundle(frame("art_a"), frame("art_b"));
    markRestored(whole);
    const inParts = bundle(brought("art_a"), bundle(brought("art_b")));

    for (const input of [brought("art_a"), whole, inParts]) {
      const copy = unmarkedCopy(input);
      expect(copy).toEqual(input);
      expect(isRestoredInput(copy)).toBe(false);
      // The nodes the load handed it to keep theirs.
      expect(isRestoredInput(input)).toBe(true);
    }
  });

  test("an empty input and a bare list stay as they are", () => {
    for (const input of ["", null, undefined, 0, [1, 2]]) expect(unmarkedCopy(input)).toBe(input);
    expect(unmarkedCopy(bundle([1, 2]))).toEqual(bundle([1, 2]));
  });
});
