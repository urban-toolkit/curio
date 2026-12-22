import { gfmTableFromMarkdown } from "mdast-util-gfm-table";
import { gfmTable } from "micromark-extension-gfm-table";

/** What `remark-parse` reads a text with, which a plugin adds to: the syntax
 *  it knows, and how what it finds becomes the tree. */
interface ParserData {
  micromarkExtensions?: unknown[];
  fromMarkdownExtensions?: unknown[];
}

/** A part of that tree. A table's children are its rows, a row's its cells,
 *  and `align` is the table's own: an entry for each column. */
interface TreeNode {
  type: string;
  value?: string;
  align?: unknown[];
  children?: TreeNode[];
}

/**
 * Keeps every word the agent wrote in a table on the page. A bar it did not
 * escape starts a new cell, in code and in a link too, so a row can hold more
 * cells than the table has columns, and those past the last column would not
 * be drawn. What they hold joins the cell in the last column, each after a
 * bar. The empty ones at the row's end hold no word and are left out.
 */
function keepEveryWord({ type, align, children = [] }: TreeNode): void {
  if (type === "table" && align) {
    for (const { children: cells = [] } of children) {
      const extra = cells.splice(align.length);
      while (extra.length && !extra.at(-1)?.children?.length) extra.pop();
      for (const { children: words = [] } of extra) {
        cells.at(-1)?.children?.push({ type: "text", value: " | " }, ...words);
      }
    }
  }
  children.forEach(keepEveryWord);
}

/**
 * Tables, which plain Markdown lacks, and nothing else of GitHub's Markdown.
 * The whole of it (`remark-gfm`) would also turn every bare address into a
 * link, strike out what lies between two "~", as in "100~200 m or 300~400 m",
 * and add checkboxes and footnotes. Every word of a table is on the page, in a
 * row with more cells than headings too (`keepEveryWord`).
 */
export function remarkTables(this: { data(): object }): (tree: TreeNode) => void {
  const data = this.data() as ParserData;
  (data.micromarkExtensions ??= []).push(gfmTable());
  (data.fromMarkdownExtensions ??= []).push(gfmTableFromMarkdown());
  return keepEveryWord;
}
