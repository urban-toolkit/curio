/**
 * A guide of docs/ as its test reads it: its text without its code blocks,
 * and its links that reach no file or no heading (portingDocs.test.ts,
 * models/bringingModelsDocs.test.ts).
 */
import * as fs from "fs";
import * as path from "path";

import { REPO_ROOT } from "./workflowPaths";

export const DOCS = path.join(REPO_ROOT, "docs");

/** The lines of *text*, each with whether it is inside a fenced code block. */
function linesWithFences(text: string): Array<{ line: string; inCode: boolean }> {
  let inCode = false;
  return text.split("\n").map((line) => {
    if (line.trimStart().startsWith("```")) {
      inCode = !inCode;
      return { line, inCode: true };
    }
    return { line, inCode };
  });
}

/** The text of *text* outside fenced code blocks. */
export function prose(text: string): string {
  return linesWithFences(text).filter((entry) => !entry.inCode).map((entry) => entry.line).join("\n");
}

/** A heading's anchor, as GitHub writes it. */
function slug(heading: string): string {
  return heading.trim().toLowerCase().replace(/[^a-z0-9_\s-]/g, "").replace(/\s/g, "-");
}

/** Every heading anchor of a Markdown file, with GitHub's suffixes for repeats. */
function anchors(text: string): Set<string> {
  const seen = new Map<string, number>();
  const out = new Set<string>();
  for (const { line, inCode } of linesWithFences(text)) {
    const match = !inCode && line.match(/^#{1,6}\s+(.*)$/);
    if (!match) continue;
    const base = slug(match[1]);
    const count = seen.get(base) ?? 0;
    out.add(count === 0 ? base : `${base}-${count}`);
    seen.set(base, count + 1);
  }
  return out;
}

/** Every link of a guide outside its code blocks, as it is written. */
export function links(text: string): string[] {
  return Array.from(prose(text).matchAll(/\]\(([^)\s]+)\)/g), (match) => match[1]);
}

/** The links of a guide in docs/ that reach no file of the repository, or no
 *  heading of the file. A link to the web is left out. */
export function brokenLinks(text: string): string[] {
  const own = anchors(text);
  const broken: string[] = [];
  for (const link of links(text)) {
    if (/^(https?:|mailto:)/.test(link)) continue;
    const [target, anchor] = link.split("#");
    if (target === "") {
      if (!own.has(anchor)) broken.push(link);
      continue;
    }
    const file = path.resolve(DOCS, decodeURIComponent(target));
    if (!fs.existsSync(file)) {
      broken.push(link);
    } else if (anchor !== undefined && !anchors(fs.readFileSync(file, "utf-8")).has(anchor)) {
      broken.push(link);
    }
  }
  return broken;
}
