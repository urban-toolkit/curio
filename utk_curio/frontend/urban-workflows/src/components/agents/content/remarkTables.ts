import { gfmTableFromMarkdown } from "mdast-util-gfm-table";
import { gfmTable } from "micromark-extension-gfm-table";

/** What `remark-parse` reads a text with, which a plugin adds to: the syntax
 *  it knows, and how what it finds becomes the tree. */
interface ParserData {
  micromarkExtensions?: unknown[];
  fromMarkdownExtensions?: unknown[];
}

/**
 * Tables, which plain Markdown lacks, and nothing else of GitHub's Markdown.
 * The whole of it (`remark-gfm`) would also turn every bare address into a
 * link, strike out the words between two "~", as in "~100 m to ~200 m", and
 * add checkboxes and footnotes.
 */
export function remarkTables(this: { data(): object }): void {
  const data = this.data() as ParserData;
  (data.micromarkExtensions ??= []).push(gfmTable());
  (data.fromMarkdownExtensions ??= []).push(gfmTableFromMarkdown());
}
