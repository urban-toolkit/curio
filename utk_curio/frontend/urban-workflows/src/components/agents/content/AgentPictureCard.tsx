import React, { useEffect, useRef, useState } from "react";

import type { AgentPicturePart } from "../../../services/agents";
import styles from "./AgentPictureCard.module.css";

/** What the dashed box of a picture no longer kept says, and the line under it. */
export const PICTURE_GONE = "Picture no longer kept";
export const PICTURES_GO =
  "Pictures go after 30 days, when this chat is cleared, or when this agent or the dataflow is removed.";

/** The tool whose pictures are of an image a node made, drawn on the server. */
export const OUTPUT_PICTURE_TOOL = "node.output.picture";

/** Whether the picture of *part* was drawn on the server, not by the asker's tab. */
function drawnOnTheServer(part: Pick<AgentPicturePart, "tool">): boolean {
  return part.tool === OUTPUT_PICTURE_TOOL;
}

/** Which of the node's images a picture shows, after the node's name: the row
 * of its output that names the file, and a video's time, with "part of" first
 * for a closer look at one; the name alone for a chart, a map or a raster. */
function whichImage(name: string, part: Pick<AgentPicturePart, "row" | "at" | "area">): string {
  const row = typeof part.row === "number" ? `, row ${part.row}` : "";
  const at = typeof part.at === "number" ? ` at ${part.at} s` : "";
  return `${part.area ? "part of " : ""}${name}${row}${at}`;
}

/** The card's title: the node, and which of its images the picture shows. */
export function pictureTitle(name: string, part: Pick<AgentPicturePart, "row" | "at" | "area">): string {
  return `Looked at ${whichImage(name, part)}`;
}

/** What a picture is, for a reader that cannot see it: the node, and how it was drawn. */
export function pictureAlt(name: string, part: Pick<AgentPicturePart, "tool" | "row" | "at" | "area">): string {
  return drawnOnTheServer(part)
    ? `Picture of ${whichImage(name, part)} as the server drew it`
    : `Picture of ${name} as your tab showed it`;
}

/** The line under the asker's own picture. */
export function askersCaption(part: Pick<AgentPicturePart, "width" | "height" | "tool">): string {
  const how = drawnOnTheServer(part) ? "As the server drew it" : "As your tab showed it";
  return `${how}, ${part.width} × ${part.height}. Only you see this picture.`;
}

/** What another member of the dataflow reads in place of the picture. */
export function othersCaption(name: string, part: Pick<AgentPicturePart, "tool"> = {}): string {
  if (drawnOnTheServer(part)) {
    return `The picture showed the node's output as ${name}'s canvas shows it, so only ${name} sees it.`;
  }
  return `The picture showed ${name}'s view, so only ${name} sees it.`;
}

/** How a picture shows the viewer: being read, read, no longer kept, the
 * asker's alone, or unread. */
export type PictureShown =
  | { kind: "reading" }
  | { kind: "shown"; url: string }
  | { kind: "gone" }
  | { kind: "theirs" }
  | { kind: "unread" };

/**
 * A picture a turn saw, as the viewer sees it: read once, for whoever asked
 * for it alone (`readPicture`, which fails with status 403 for anyone else
 * and 404 once the picture is no longer kept). `theirs` when the viewer is
 * not the asker. A picture's own card and a report's finding read it so.
 */
export function useAskersPicture(
  pictureId: string,
  askedBy: { account?: string } | undefined,
  viewerAccount: string | null,
  readPicture?: (pictureId: string) => Promise<Blob>,
): { state: PictureShown; theirs: boolean } {
  const mine = viewerAccount !== null && askedBy?.account === viewerAccount;
  const [shown, setShown] = useState<PictureShown>({ kind: "reading" });
  // The reader is drawn anew with its chat; the picture is read once per card.
  const readRef = useRef(readPicture);
  readRef.current = readPicture;
  useEffect(() => {
    const read = readRef.current;
    if (!mine || !read) return;
    let live = true;
    let url: string | null = null;
    setShown({ kind: "reading" });
    read(pictureId).then(
      (blob) => {
        if (!live) return;
        url = URL.createObjectURL(blob);
        setShown({ kind: "shown", url });
      },
      (error: unknown) => {
        if (!live) return;
        const status = (error as { status?: number } | null)?.status;
        setShown({ kind: status === 404 ? "gone" : status === 403 ? "theirs" : "unread" });
      },
    );
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [mine, pictureId]);
  // With nothing to read it through, the asker's card says what it showed.
  const state: PictureShown = !readPicture && shown.kind === "reading" ? { kind: "unread" } : shown;
  return { state, theirs: !mine || state.kind === "theirs" };
}

/**
 * A picture the turn saw of a chart or a map (view.picture), or of an image a
 * node made, drawn on the server (node.output.picture), on a card of its
 * own, as the boards draw it: "Looked at" the view, or the node with the row
 * and the time of its image, then, in the asker's chat, the picture, read for
 * them alone (`readPicture`), with its size. Every other member of the
 * dataflow reads that the picture showed what the asker sees, which only the
 * asker sees. A picture no longer kept shows a dashed box that says so and
 * when pictures go.
 */
export const AgentPictureCard: React.FC<{
  part: AgentPicturePart;
  /** The viewer's account: only whoever asked sees the picture. */
  viewerAccount: string | null;
  /** The name the node's header shows now, null when it is not on the canvas. */
  nodeName?: string | null;
  /** Reads the picture's bytes; it fails with status 403 for anyone but the
   * asker, and 404 once the picture is no longer kept. */
  readPicture?: (pictureId: string) => Promise<Blob>;
}> = ({ part, viewerAccount, nodeName = null, readPicture }) => {
  const { state, theirs } = useAskersPicture(part.pictureId, part.askedBy, viewerAccount, readPicture);
  const name = nodeName ?? (part.title || part.nodeId);
  const asker = part.askedBy?.name || "whoever asked";
  return (
    <div className={styles.card} data-curio-picture={part.pictureId}>
      <span className={styles.title}>
        <svg className={styles.eye} width="14" height="10" viewBox="0 0 14 10" aria-hidden="true">
          <path
            d="M1 5c1.6-2.6 3.6-4 6-4s4.4 1.4 6 4c-1.6 2.6-3.6 4-6 4S2.6 7.6 1 5z"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.3"
          />
          <circle cx="7" cy="5" r="1.8" fill="currentColor" />
        </svg>
        {pictureTitle(name, part)}
      </span>
      {theirs ? (
        <span className={styles.caption}>{othersCaption(asker, part)}</span>
      ) : state.kind === "gone" ? (
        <>
          <div className={styles.gone}>{PICTURE_GONE}</div>
          <span className={styles.caption}>{PICTURES_GO}</span>
        </>
      ) : (
        <>
          {state.kind === "shown" ? (
            <img className={styles.thumb} src={state.url} alt={pictureAlt(name, part)} />
          ) : state.kind === "reading" ? (
            <div className={styles.thumb} aria-hidden="true" />
          ) : null}
          <span className={styles.caption}>{askersCaption(part)}</span>
        </>
      )}
    </div>
  );
};
