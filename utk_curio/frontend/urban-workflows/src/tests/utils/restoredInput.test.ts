/** Which inputs a load brought: each value it hands down, and a bundle of nothing
 *  else. And which bring nothing new here, so drawing them is no run. */
import { bringsNothingNew, isRestoredInput, markOnlyShown, markRestored, unmarkedCopy } from "../../utils/restoredInput";
import { isSelectionEcho, markSelectionEcho } from "../../utils/selectionEcho";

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

describe("an input that brings nothing new here", () => {
  const shown = (path: string) => {
    const input = frame(path);
    markOnlyShown(input);
    return input;
  };

  test("is one a load brought, or one only shown here, which no load did", () => {
    expect(bringsNothingNew(brought("art_a"), undefined)).toBe(true);
    expect(bringsNothingNew(shown("art_a"), undefined)).toBe(true);
    expect(isRestoredInput(shown("art_a"))).toBe(false);
  });

  test("and none that a run or a connection made here", () => {
    expect(bringsNothingNew(frame("art_a"), undefined)).toBe(false);
    expect(bringsNothingNew(frame("art_a"), shown("art_a"))).toBe(false);
    expect(bringsNothingNew(unmarkedCopy(shown("art_a")), undefined)).toBe(false);
  });

  test("of several, those that changed since the last draw decide", () => {
    const ran = frame("art_b");
    expect(bringsNothingNew(bundle(shown("art_a"), ran), bundle(frame("art_0"), ran))).toBe(true);
    expect(bringsNothingNew(bundle(shown("art_a"), ran), undefined)).toBe(false);
    expect(bringsNothingNew(bundle(shown("art_a"), frame("art_c")), bundle(shown("art_0"), ran))).toBe(false);
    // One comes back beside the one input the node still had, on the circle above it.
    expect(bringsNothingNew(bundle(shown("art_a"), shown("art_b")), ran)).toBe(true);
  });

  test("the same inputs in a new bundle, either alone once the other is taken off, and none at all bring nothing", () => {
    const [a, b] = [frame("art_a"), frame("art_b")];
    expect(bringsNothingNew(bundle(a, b), bundle(a, b))).toBe(true);
    expect(bringsNothingNew(a, bundle(a, b))).toBe(true);
    expect(bringsNothingNew(b, bundle(a, b))).toBe(true);
    for (const empty of ["", null, undefined]) expect(bringsNothingNew(empty, a)).toBe(true);
  });

  test("nor does a selection coming back, on one circle or as a pool's tables", () => {
    const [a, b] = [frame("art_a"), frame("art_b")];
    expect(bringsNothingNew(bundle(markSelectionEcho(frame("art_a")), b), bundle(a, b))).toBe(true);
    expect(bringsNothingNew(markSelectionEcho(bundle(frame("art_a"), frame("art_b"))), bundle(a, b))).toBe(true);
  });

  test("a pool's tables, handed on as one value, are marked whole", () => {
    const tables = bundle(frame("art_a"), frame("art_b"));
    markOnlyShown(tables);
    expect(bringsNothingNew(tables, undefined)).toBe(true);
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

  test("and is no selection coming back, though the source handed one on last", () => {
    const echo = () => markSelectionEcho(frame("art_a"), "chart");
    for (const input of [echo(), bundle(echo(), frame("art_b")), markSelectionEcho(bundle(frame("art_a")))]) {
      const copy = unmarkedCopy(input);
      expect(bringsNothingNew(copy, undefined)).toBe(false);
      expect(isSelectionEcho(copy)).toBe(false);
    }
  });

  test("an empty input and a bare list stay as they are", () => {
    for (const input of ["", null, undefined, 0, [1, 2]]) expect(unmarkedCopy(input)).toBe(input);
    expect(unmarkedCopy(bundle([1, 2]))).toEqual(bundle([1, 2]));
  });
});
