/**
 * What a node shows of a long stdout: its last characters, from a word it
 * printed whole, so each word shown is a word of what the node printed.
 */
import { executionResultOutput } from '../../utils/executionResult';

const OUTPUT = { path: 'art-1', dataType: 'dataframe' };

/** White space as the server reads it: Python's `\s`. */
const SERVER_SPACE = /[\t\n\v\f\r \x1c-\x1f\x85\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/;

/** The words of *text*, in order, between white space as the server reads it. */
function words(text: string): string[] {
  return text.split(SERVER_SPACE).filter(Boolean);
}

describe("a node's long stdout", () => {
  test('shows its last characters from a word it printed whole', () => {
    const word = 'w'.repeat(40);
    // The last 4000 characters start halfway through the long word.
    const printed = 'filler '.repeat(700) + word + ' end'.repeat(995);
    const { shown } = executionResultOutput({ stdout: [printed], stderr: '', output: OUTPUT });
    const [heading, note, tail] = String(shown.content).split('\n');

    expect(heading).toBe('stdout:');
    expect(note).toContain('truncated');
    expect(tail.length).toBeGreaterThan(0);
    expect(tail.length).toBeLessThanOrEqual(4000);
    const printedWords = new Set(words(printed));
    for (const shownWord of words(tail)) {
      expect(printedWords.has(shownWord)).toBe(true);
    }
  });

  test('cuts only where the server reads white space', () => {
    const cap = 4000;
    const piece = ['k3', 'y4'].join('');
    const after = (piece + ' end'.repeat(1000)).slice(0, cap - 1);
    const printed = 'filler '.repeat(10) + 'x\ufeff' + after;
    const { shown } = executionResultOutput({ stdout: [printed], stderr: '', output: OUTPUT });
    const [, , tail] = String(shown.content).split('\n');

    expect(tail.length).toBeGreaterThan(0);
    const printedWords = new Set(words(printed));
    for (const shownWord of words(tail)) {
      expect(printedWords.has(shownWord)).toBe(true);
    }
  });

  test('counts its characters as the server counts them', () => {
    const wide = String.fromCodePoint(0x1f600);
    // 3552 characters as Python counts them, but 6552 UTF-16 units.
    const printed = 'x'.repeat(50) + ' ' + wide.repeat(3000) + ' ' + 'z'.repeat(500);
    const { shown } = executionResultOutput({ stdout: [printed], stderr: '', output: OUTPUT });

    expect(shown.content).toBe(`stdout:\n${printed}\nSaved to file: ${OUTPUT.path}`);
  });

  test('keeps the last 4000 characters as the server counts them', () => {
    const wide = String.fromCodePoint(0x1f600);
    // The last 4001 characters start with a space, then 4000 wide ones.
    const printed = 'filler '.repeat(20) + wide.repeat(4000);
    const { shown } = executionResultOutput({ stdout: [printed], stderr: '', output: OUTPUT });
    const [, note, tail] = String(shown.content).split('\n');

    expect(note).toContain('truncated');
    expect(tail).toBe(wide.repeat(4000));
  });

  test.each(['\x1c', '\x1d', '\x1e', '\x1f', '\x85'])('guard: cuts just past %j, white space as the server reads it', (space) => {
    const printed = 'a'.repeat(4500) + space + 'b'.repeat(3999);
    const { shown } = executionResultOutput({ stdout: [printed], stderr: '', output: OUTPUT });
    const [, , tail] = String(shown.content).split('\n');

    expect(tail).toBe('b'.repeat(3999));
  });

  test('guard: a stdout within the bound is shown whole', () => {
    const printed = 'one line\nand another';
    const { shown } = executionResultOutput({ stdout: printed.split('\n'), stderr: '', output: OUTPUT });

    expect(shown.content).toBe(`stdout:\n${printed}\nSaved to file: ${OUTPUT.path}`);
  });
});
