/** Which inputs a load brought: each value it hands down, and a bundle of nothing else. */
import { isRestoredInput, markRestored } from "../../utils/restoredInput";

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
