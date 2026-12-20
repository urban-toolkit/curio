/**
 * A behavior registers beside its hook how its tab draws an agent's picture
 * of a view its template declares (registry/behaviorRegistry), and a tab
 * answers view.picture by the way the ask's behavior registers
 * (providers/agents/pictureAnswers). A package's `behaviors.js` registers its
 * way through `window.curio.registerBehavior`, as the built-in behaviors do
 * (registry/builtinBehaviors): by the drawer its node's view hands over
 * (`window.curio.providePicture`), or by a way of its own. A behavior that
 * registers no way draws no picture.
 *
 * The registry's side-effect imports (built-in behaviors, icons, grammar
 * adapters) are stubbed: only the `window.curio` it publishes is under test.
 */
jest.mock("../../registry/builtinBehaviors", () => ({}));
jest.mock("../../registry/iconRegistry", () => ({}));
jest.mock("../../adapters/vegaLiteAdapter", () => ({}));
jest.mock("../../adapters/autkGrammarAdapter", () => ({}));

import "../../registry";
import {
  answerPictureAsk,
  forgetPictureAnswers,
  type PictureAnswerWays,
  type PictureAsk,
} from "../../providers/agents/pictureAnswers";
import { behaviorPicture } from "../../registry/behaviorRegistry";
import {
  pictureOfTheMountedView,
  pictureWithinBounds,
  providePicture,
  svgPicture,
  type ViewPicture,
} from "../../utils/viewPictures";

const PNG = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });
/** A hook that draws nothing: these tests use a behavior's picture alone. */
const NO_HOOK = () => ({});

/** What the main bundle published for package bundles. */
function curio(): any {
  return (window as any).curio;
}

/** A turn's ask for a picture of node *nodeId*, whose template names *behavior*. */
function ask(requestId: string, nodeId: string, behavior: string, view: string | null = null): PictureAsk {
  return { requestId, nodeId, view, behavior, account: "9" };
}

/** Answer *picture* as a tab does, keeping what it sends; no wait before a decline. */
async function answered(picture: PictureAsk): Promise<unknown[]> {
  const sent: unknown[] = [];
  const ways: Partial<PictureAnswerWays> = {
    send: async (answer) => {
      sent.push(answer);
    },
    wait: async () => undefined,
  };
  await answerPictureAsk("p1", "a1", "k1", picture, ways);
  return sent;
}

beforeEach(() => forgetPictureAnswers());

describe("a package's behavior draws an agent's picture as the built-in ones do", () => {
  test("the main bundle hands packages the registry and the helpers the built-in behaviors draw with", () => {
    expect(curio().providePicture).toBe(providePicture);
    expect(curio().pictureOfTheMountedView).toBe(pictureOfTheMountedView);
    expect(curio().pictureWithinBounds).toBe(pictureWithinBounds);
    expect(curio().svgPicture).toBe(svgPicture);
  });

  test("a behavior registered with the built-in way draws by the drawer its node's view hands over", async () => {
    curio().registerBehavior("stand-in-chart", NO_HOOK, { picture: curio().pictureOfTheMountedView });
    expect(behaviorPicture("stand-in-chart")).toBe(pictureOfTheMountedView);
    const drawer = jest.fn(async (): Promise<ViewPicture> => ({ png: PNG, width: 150, height: 110 }));
    const takeBack = curio().providePicture("n1", drawer);
    try {
      expect(await answered(ask("r1", "n1", "stand-in-chart"))).toEqual([PNG]);
      expect(drawer).toHaveBeenCalledWith(null);
      // A tab that shows no view of the node has drawn nothing.
      expect(await answered(ask("r2", "n2", "stand-in-chart"))).toEqual([{ declined: "not-drawn" }]);
    } finally {
      takeBack();
    }
  });

  test("a behavior registered with a way of its own draws by it, asked for the node and the view", async () => {
    const own = jest.fn(async (): Promise<ViewPicture> => ({ png: PNG, width: 320, height: 200 }));
    curio().registerBehavior("stand-in-plot", NO_HOOK, { picture: own });
    expect(await answered(ask("r1", "n3", "stand-in-plot", "histogram"))).toEqual([PNG]);
    expect(own).toHaveBeenCalledWith("n3", "histogram");
  });

  test("a behavior registered with no way draws no picture, and neither does one never registered", async () => {
    curio().registerBehavior("stand-in-table", NO_HOOK);
    expect(behaviorPicture("stand-in-table")).toBeNull();
    expect(await answered(ask("r1", "n4", "stand-in-table"))).toEqual([{ declined: "no-picture" }]);
    expect(await answered(ask("r2", "n4", "never-registered"))).toEqual([{ declined: "no-picture" }]);
  });
});
