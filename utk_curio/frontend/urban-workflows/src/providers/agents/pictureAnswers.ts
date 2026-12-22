/**
 * A turn's view.picture asks the asker's tab for a picture of a view a node's
 * template declares, such as a chart, a map or a plot (`picture_asked`,
 * agents/application/view_pictures.py). The tab draws the view with the view's
 * own code, by the way the behavior the ask names registers
 * (registry/behaviorRegistry `behaviorPicture`, utils/viewPictures), and
 * sends the picture, or why it drew none, to the turn's route
 * (`agentsApi.answerPicture`). A behavior that registers no way draws none
 * (`no-picture`).
 *
 * Only the asker's tabs answer: those of the account that asked, heard
 * through the room (usePictureAnswers), and the tab that follows its own ask
 * by its stream (useAgentSession). Each tab answers a request once. The
 * first answer wins and the server refuses any other (409), as it refuses an
 * answer once the call no longer waits: such a refusal ends the answer.
 *
 * A tab that draws the view sends its picture as soon as it is drawn. A tab
 * that cannot says why only after `DECLINE_AFTER_MS`, so that another tab of
 * the asker's that draws the view answers first. A draw that takes longer
 * than `DRAW_WITHIN_MS`, well within the call's wait, is a draw that failed.
 */
import { behaviorPicture } from "../../registry/behaviorRegistry";
import { agentsApi } from "../../services/agents";
import {
  drawFailed,
  type BehaviorPicture,
  type PictureDecline,
  type ViewPicture,
} from "../../utils/viewPictures";

/** The event of a turn that asks its asker's tab for a picture. */
export const PICTURE_ASKED_EVENT = "picture_asked";

/** How long a tab draws before its draw counts as failed, in milliseconds. An
 * Autark map takes up to 10 seconds of it to get the tiles its view needs
 * (adapters/node/autkMapTiles `tilesSettled`), then reads itself. */
export const DRAW_WITHIN_MS = 15_000;
/** How long a tab that drew no picture waits before it says why, in milliseconds. */
export const DECLINE_AFTER_MS = 2_000;

/** What a turn asks a tab to draw. */
export interface PictureAsk {
  requestId: string;
  nodeId: string;
  /** One map or plot of an Autark node, by its id; null for a chart, or the
   * node's first map (its first plot when it draws no map). */
  view: string | null;
  /** The behavior the node's template names, by whose way the tab draws; null when the event names none. */
  behavior: string | null;
  /** The account of whoever asked, whose tabs alone answer; null when the event names none. */
  account: string | null;
}

/** The ask a `picture_asked` event's data holds, or null when it holds none. */
export function pictureAskOf(data: unknown): PictureAsk | null {
  if (!data || typeof data !== "object") return null;
  const { requestId, nodeId, view, behavior, askedBy } = data as Record<string, unknown>;
  if (typeof requestId !== "string" || !requestId || typeof nodeId !== "string" || !nodeId) return null;
  const account = (askedBy as { account?: unknown } | null | undefined)?.account;
  return {
    requestId,
    nodeId,
    view: typeof view === "string" && view.trim() ? view : null,
    behavior: typeof behavior === "string" && behavior ? behavior : null,
    account: typeof account === "string" && account ? account : null,
  };
}

/** What an answer is drawn and sent with; a test hands its own. */
export interface PictureAnswerWays {
  /** How the behavior an ask names draws a picture in this tab (registry/behaviorRegistry). */
  pictureOf: (behavior: string | null) => BehaviorPicture | null;
  send: (answer: Blob | { declined: PictureDecline }) => Promise<unknown>;
  wait: (ms: number) => Promise<void>;
  drawWithinMs: number;
  declineAfterMs: number;
}

/** The requests this tab answered or is answering, the oldest first. */
const answered = new Set<string>();
/** How many requests the tab remembers having answered. */
const REMEMBERED = 500;

/** Forget every request this tab answered: for a test. */
export function forgetPictureAnswers(): void {
  answered.clear();
}

/** The picture *ask* asks for, drawn by the way its behavior registers
 * within *withinMs*; a behavior that registers none draws none, and a draw
 * that throws or ends later failed, the console saying which. */
async function drawn(ask: PictureAsk, pictureOf: PictureAnswerWays["pictureOf"], withinMs: number): Promise<ViewPicture> {
  const picture = pictureOf(ask.behavior);
  if (!picture) return { declined: "no-picture" };
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<null>((resolve) => {
    timer = setTimeout(() => resolve(null), withinMs);
  });
  try {
    return (
      (await Promise.race([picture(ask.nodeId, ask.view), late])) ??
      drawFailed(`node ${ask.nodeId} was not drawn within ${withinMs} ms`)
    );
  } catch (error) {
    return drawFailed(`drawing node ${ask.nodeId} threw:`, error);
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Answer the picture *ask* of the ask *askId* of *attachmentId*'s chat:
 * draw it, then send it, or why none was drawn. A request this tab answered
 * before is not answered again.
 */
export async function answerPictureAsk(
  projectId: string,
  attachmentId: string,
  askId: string,
  ask: PictureAsk,
  ways: Partial<PictureAnswerWays> = {},
): Promise<void> {
  if (answered.has(ask.requestId)) return;
  answered.add(ask.requestId);
  if (answered.size > REMEMBERED) answered.delete(answered.values().next().value as string);
  const send = ways.send ?? ((answer) => agentsApi.answerPicture(projectId, attachmentId, askId, ask.requestId, answer));
  const wait = ways.wait ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
  const picture = await drawn(ask, ways.pictureOf ?? behaviorPicture, ways.drawWithinMs ?? DRAW_WITHIN_MS);
  if ("declined" in picture) await wait(ways.declineAfterMs ?? DECLINE_AFTER_MS);
  try {
    await send("declined" in picture ? { declined: picture.declined } : picture.png);
  } catch {
    // Another tab answered first, or the call no longer waits (409): the
    // turn goes on without this answer.
  }
}
