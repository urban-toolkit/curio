/**
 * A turn's view.picture asks the asker's tab for a picture of a view a node's
 * template declares (providers/agents/pictureAnswers). The tab draws the view
 * by the way the behavior the ask names registers, and sends its picture at
 * once, or says why it drew none only after a while, so that another tab of
 * the asker's that draws the view answers first; a behavior that registers
 * no way draws none. Each request is answered once, though the room and a
 * tab's own stream may both bring it; a draw that throws or takes too long
 * is a draw that failed, and the console says which; and an answer the
 * server refuses (another tab's came first, or the call no longer waits)
 * ends quietly.
 */
import { MAP_READ_PAUSE_MS, MAP_READS } from "../../adapters/node/autkMapDrawing";
import { SETTLE_WITHIN_MS } from "../../adapters/node/autkMapTiles";
import { agentsApi } from "../../services/agents";
import {
  answerPictureAsk,
  DECLINE_AFTER_MS,
  DRAW_WITHIN_MS,
  forgetPictureAnswers,
  pictureAskOf,
  type PictureAnswerWays,
  type PictureAsk,
} from "../../providers/agents/pictureAnswers";
import { registerBehavior } from "../../registry/behaviorRegistry";
import type { NodeBehaviorHook } from "../../registry/types";
import {
  PICTURE_WARNING,
  pictureOfTheMountedView,
  providePicture,
  type BehaviorPicture,
  type PictureDrawer,
} from "../../utils/viewPictures";

const PNG = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });
const ASK: PictureAsk = { requestId: "r1", nodeId: "chart", view: null, behavior: "vega", account: "9" };
/** A hook that draws nothing: the tests here use a behavior's other ways alone. */
const NO_HOOK = (() => ({})) as unknown as NodeBehaviorHook;

/** The ways a test answers with: the behavior "vega" draws the node "chart"
 * by *drawer*, as the built-in behavior draws by the drawer its view hands
 * over, and no other behavior draws; what is sent and waited for is kept. */
function answering(drawer: PictureDrawer | null, overrides: Partial<PictureAnswerWays> = {}) {
  const sent: unknown[] = [];
  const waits: number[] = [];
  const vega: BehaviorPicture = async (nodeId, view) =>
    nodeId === "chart" && drawer ? drawer(view) : { declined: "not-drawn" };
  const ways: PictureAnswerWays = {
    pictureOf: (behavior) => (behavior === "vega" ? vega : null),
    send: async (answer) => {
      sent.push(answer);
    },
    wait: async (ms) => {
      waits.push(ms);
    },
    drawWithinMs: 50,
    declineAfterMs: DECLINE_AFTER_MS,
    ...overrides,
  };
  return { ways, sent, waits };
}

beforeEach(() => {
  forgetPictureAnswers();
  jest.restoreAllMocks();
});

describe("the ask a turn's event holds", () => {
  test("reads the request, the node, the view, the node's behavior and the account of whoever asked", () => {
    expect(
      pictureAskOf({
        requestId: "r1", nodeId: "n1", view: "towers", behavior: "autk-grammar", askedBy: { account: "9", name: "Ana" },
      }),
    ).toEqual({ requestId: "r1", nodeId: "n1", view: "towers", behavior: "autk-grammar", account: "9" });
  });

  test("an event with no request or no node is no ask, and an empty view or behavior is none", () => {
    expect(pictureAskOf(null)).toBeNull();
    expect(pictureAskOf({ nodeId: "n1" })).toBeNull();
    expect(pictureAskOf({ requestId: "r1", nodeId: "" })).toBeNull();
    expect(pictureAskOf({ requestId: "r1", nodeId: "n1", view: " ", behavior: "", askedBy: null })).toEqual({
      requestId: "r1", nodeId: "n1", view: null, behavior: null, account: null,
    });
  });
});

describe("a tab's answer", () => {
  test("a tab that draws the view sends its picture at once", async () => {
    const drawer = jest.fn(async () => ({ png: PNG, width: 150, height: 110 }));
    const { ways, sent, waits } = answering(drawer);
    await answerPictureAsk("p1", "a1", "k1", { ...ASK, view: "towers" }, ways);
    expect(drawer).toHaveBeenCalledWith("towers");
    expect(sent).toEqual([PNG]);
    expect(waits).toEqual([]);
  });

  test("each request is answered once, though the room and the tab's own stream both bring it", async () => {
    const drawer = jest.fn(async () => ({ png: PNG, width: 150, height: 110 }));
    const { ways, sent } = answering(drawer);
    await Promise.all([answerPictureAsk("p1", "a1", "k1", ASK, ways), answerPictureAsk("p1", "a1", "k1", ASK, ways)]);
    await answerPictureAsk("p1", "a1", "k1", ASK, ways);
    expect(drawer).toHaveBeenCalledTimes(1);
    expect(sent).toEqual([PNG]);
    await answerPictureAsk("p1", "a1", "k1", { ...ASK, requestId: "r2" }, ways);
    expect(sent).toEqual([PNG, PNG]);
  });

  test("a tab that holds no view of the node says it drew nothing, only after a while", async () => {
    const { ways, sent, waits } = answering(null);
    await answerPictureAsk("p1", "a1", "k1", ASK, ways);
    expect(waits).toEqual([DECLINE_AFTER_MS]);
    expect(sent).toEqual([{ declined: "not-drawn" }]);
  });

  test("a view's own reason for drawing none is sent after the same while", async () => {
    const { ways, sent, waits } = answering(async () => ({ declined: "no-view" }));
    await answerPictureAsk("p1", "a1", "k1", { ...ASK, view: "histogram" }, ways);
    expect(waits).toEqual([DECLINE_AFTER_MS]);
    expect(sent).toEqual([{ declined: "no-view" }]);
  });

  test("a behavior that registers no way to draw a picture draws none, and says so after the same while", async () => {
    const drawer = jest.fn(async () => ({ png: PNG, width: 150, height: 110 }));
    const { ways, sent, waits } = answering(drawer);
    await answerPictureAsk("p1", "a1", "k1", { ...ASK, behavior: "stand-in-view" }, ways);
    await answerPictureAsk("p1", "a1", "k1", { ...ASK, requestId: "r2", behavior: null }, ways);
    expect(drawer).not.toHaveBeenCalled();
    expect(waits).toEqual([DECLINE_AFTER_MS, DECLINE_AFTER_MS]);
    expect(sent).toEqual([{ declined: "no-picture" }, { declined: "no-picture" }]);
  });

  test("a draw that throws is a draw that failed, and the console says it threw", async () => {
    const gone = new Error("the canvas is gone");
    const { ways, sent } = answering(async () => {
      throw gone;
    });
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    await answerPictureAsk("p1", "a1", "k1", ASK, ways);
    expect(sent).toEqual([{ declined: "draw-failed" }]);
    expect(warn.mock.calls).toEqual([[`${PICTURE_WARNING} draw-failed: drawing node chart threw:`, gone]]);
  });

  test("a draw that takes too long is a draw that failed, and the console says it was late", async () => {
    const { ways, sent } = answering(() => new Promise(() => undefined), { drawWithinMs: 20 });
    const warn = jest.spyOn(console, "warn").mockImplementation(() => undefined);
    await answerPictureAsk("p1", "a1", "k1", ASK, ways);
    expect(sent).toEqual([{ declined: "draw-failed" }]);
    expect(warn.mock.calls).toEqual([[`${PICTURE_WARNING} draw-failed: node chart was not drawn within 20 ms`]]);
  });

  test("an answer the server refuses ends quietly", async () => {
    const refused = Object.assign(new Error("the picture was answered already, or no longer waits"), { status: 409 });
    const { ways } = answering(async () => ({ png: PNG, width: 150, height: 110 }), {
      send: async () => {
        throw refused;
      },
    });
    await expect(answerPictureAsk("p1", "a1", "k1", ASK, ways)).resolves.toBeUndefined();
  });

  test("by default the way the ask's behavior registers draws it, and the turn's route takes the answer", async () => {
    // As registry/builtinBehaviors registers the Vega-Lite behavior: by the
    // drawer the node's mounted view hands over.
    registerBehavior("stand-in-chart", NO_HOOK, { picture: pictureOfTheMountedView });
    const answer = jest.spyOn(agentsApi, "answerPicture").mockResolvedValue({ askId: "k1", requestId: "r1", answered: true });
    const takeBack = providePicture("chart", async () => ({ png: PNG, width: 150, height: 110 }));
    try {
      await answerPictureAsk("p1", "a1", "k1", { ...ASK, behavior: "stand-in-chart" });
    } finally {
      takeBack();
    }
    expect(answer).toHaveBeenCalledWith("p1", "a1", "k1", "r1", PNG);
  });

  test("a tab waits a while before it declines, and gives a draw time to end, both well within the call's wait", () => {
    // The call waits for an answer up to 20 s (agents/domain/pictures.py WAIT_S).
    expect(DECLINE_AFTER_MS).toBeGreaterThan(0);
    expect(DECLINE_AFTER_MS + DRAW_WITHIN_MS).toBeLessThan(20_000);
  });

  test("a map read again while a read shows nothing waits a small share of the draw time in all", () => {
    // adapters/node/autkMapDrawing mapPicture: MAP_READS reads, MAP_READ_PAUSE_MS apart.
    expect(MAP_READS).toBeGreaterThan(1);
    expect((MAP_READS - 1) * MAP_READ_PAUSE_MS).toBeLessThanOrEqual(DRAW_WITHIN_MS / 4);
  });

  test("a map whose tiles took all the time a picture waits for them still has seconds to be read in", () => {
    const readFor = (MAP_READS - 1) * MAP_READ_PAUSE_MS;
    expect(DRAW_WITHIN_MS - SETTLE_WITHIN_MS - readFor).toBeGreaterThanOrEqual(3_000);
  });
});
