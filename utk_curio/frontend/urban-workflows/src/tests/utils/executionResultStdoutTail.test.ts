/**
 * What a node shows of a long stdout: its last characters, from a word it
 * printed whole, so each word shown is a word of what the node printed.
 */
import { executionResultOutput } from '../../utils/executionResult';

const OUTPUT = { path: 'art-1', dataType: 'dataframe' };

/** The words of *text*, in order. */
function words(text: string): string[] {
  return text.split(/\s+/).filter(Boolean);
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

  test('guard: a stdout within the bound is shown whole', () => {
    const printed = 'one line\nand another';
    const { shown } = executionResultOutput({ stdout: printed.split('\n'), stderr: '', output: OUTPUT });

    expect(shown.content).toBe(`stdout:\n${printed}\nSaved to file: ${OUTPUT.path}`);
  });
});
