import React from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

/**
 * A skill's details show its pictures, right after its description and only
 * when it has one: each on a card of its own, no wider than it is, with its
 * caption under it and as its alt text.
 *
 * A picture is read with the sign-in, by its path in the skill's folder. Its
 * box has its shape before it arrives, so nothing moves when it does. One
 * that could not be read, or that the browser cannot draw, says so.
 */

const mockApiFetch = jest.fn();
jest.mock("../../utils/authApi", () => ({
  getToken: () => "tok",
  apiFetch: (path: string) => mockApiFetch(path),
}));
jest.mock("../../utils/backendUrl", () => ({ backendUrl: () => "http://backend.test" }));

import { SkillDetailModal } from "../../components/skills/catalog/SkillDetailModal";
import type { SkillCard, SkillPicture } from "../../services/agents";

const PITS: SkillPicture = {
  path: "assets/pits.png",
  caption: "Five kinds of tree pit, one drawing each",
  width: 870,
  height: 936,
};
/** One the skill's text leads nowhere to, so its caption is its path. */
const LEAF: SkillPicture = { path: "assets/a leaf.jpg", caption: "assets/a leaf.jpg", width: 40, height: 30 };
const FILES = [LEAF.path, PITS.path, "references/species.md"];
const CARD: SkillCard = {
  name: "street-trees",
  description: "Use this skill when a dataflow counts street trees.",
  files: FILES,
  behaviors: [],
  features: [],
  nodeKinds: [],
  core: false,
  source: "yours",
  agents: [],
};
const SERVED = "http://backend.test/api/agents/skills/street-trees/pictures";
const FAILED = "This picture could not be loaded.";

/** Answers the read of a picture's bytes, by the address it asked. */
let answers: Map<string, (reply: unknown) => void>;
let fetchMock: jest.Mock;
const real = { fetch: global.fetch, create: URL.createObjectURL, revoke: URL.revokeObjectURL };

beforeEach(() => {
  mockApiFetch.mockReset();
  answers = new Map();
  fetchMock = jest.fn((url: string) => new Promise((resolve) => answers.set(url, resolve)));
  global.fetch = fetchMock as unknown as typeof fetch;
  let made = 0;
  URL.createObjectURL = jest.fn(() => `blob:picture-${(made += 1)}`);
  URL.revokeObjectURL = jest.fn();
});

afterEach(() => {
  // Unmounted first: a drawn picture gives its object URL back.
  cleanup();
  global.fetch = real.fetch;
  URL.createObjectURL = real.create;
  URL.revokeObjectURL = real.revoke;
});

/** The skill's details once its text has arrived, with *pictures*. */
async function openDetails(pictures?: SkillPicture[]) {
  mockApiFetch.mockResolvedValue({ name: CARD.name, text: "## Street trees", files: FILES, pictures });
  render(<SkillDetailModal skill={CARD} onClose={() => {}} />);
  const dialog = await screen.findByRole("dialog", { name: "Skill details" });
  await waitFor(() => expect(dialog.querySelector("details")).not.toBeNull());
  expect(mockApiFetch).toHaveBeenCalledWith("/api/agents/skills/street-trees");
  return dialog;
}

const headings = (dialog: HTMLElement) =>
  within(dialog).getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);

/** The card of *picture* in the details. */
const cardOf = (dialog: HTMLElement, picture: SkillPicture) =>
  dialog.querySelector(`figure[data-curio-skill-picture="${picture.path}"]`) as HTMLElement;

/** The box *picture* is drawn in. */
const boxOf = (dialog: HTMLElement, picture: SkillPicture) =>
  within(cardOf(dialog, picture)).getByRole("group", { name: "Picture" }).firstElementChild as HTMLElement;

const caption = (card: HTMLElement) => card.querySelector("figcaption")?.textContent;

/** The server's reply to the read of *picture*. */
const reply = (picture: SkillPicture, answer: unknown) =>
  act(async () => answers.get(`${SERVED}/${encodeURI(picture.path)}`)?.(answer));

const arrives = (picture: SkillPicture) =>
  reply(picture, { ok: true, blob: () => Promise.resolve(new Blob(["bytes"], { type: "image/png" })) });

describe("a skill's pictures in its details", () => {
  it("come right after the description, each with its caption under it and as its alt text", async () => {
    const dialog = await openDetails([PITS, LEAF]);
    expect(headings(dialog)).toEqual([
      "Description", "Pictures", "Serves", "Used by", "Skill info", "Text", "Files",
    ]);
    const asked = { headers: { Authorization: "Bearer tok" }, signal: expect.any(AbortSignal) };
    expect(fetchMock.mock.calls).toEqual([
      [`${SERVED}/assets/pits.png`, asked],
      [`${SERVED}/assets/a%20leaf.jpg`, asked],
    ]);
    await arrives(PITS);
    await arrives(LEAF);
    expect(Array.from(dialog.querySelectorAll("figure"))).toEqual([cardOf(dialog, PITS), cardOf(dialog, LEAF)]);
    [PITS, LEAF].forEach((picture, at) => {
      const card = cardOf(dialog, picture);
      expect(within(card).getByRole("img", { name: picture.caption })).toHaveAttribute("src", `blob:picture-${at + 1}`);
      expect(card.querySelector("img")).toHaveAttribute("alt", picture.caption);
      expect(caption(card)).toBe(picture.caption);
      // The caption is what follows the picture.
      expect(card.lastElementChild?.tagName).toBe("FIGCAPTION");
    });
    // The files are listed as ever, the pictures among them.
    const files = within(dialog).getByRole("heading", { name: "Files" }).closest("section") as HTMLElement;
    expect(within(files).getAllByRole("listitem").map((item) => item.textContent)).toEqual(FILES);
  });

  it.each([[[]], [undefined]])("have no section when the skill has none: %j", async (pictures) => {
    const dialog = await openDetails(pictures);
    expect(headings(dialog)).toEqual(["Description", "Serves", "Used by", "Skill info", "Text", "Files"]);
    expect(dialog.querySelector("figure")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keep their places while they load, each in a box of its own shape that is no wider than it is", async () => {
    const dialog = await openDetails([PITS, LEAF]);
    const shape = (picture: SkillPicture) => {
      const { aspectRatio, maxWidth, minWidth } = boxOf(dialog, picture).style;
      return { aspectRatio, maxWidth, minWidth };
    };
    // A wide one shrinks with the window down to 640 pixels, then scrolls; a small one keeps its size.
    const shapes = [
      { aspectRatio: "870 / 936", maxWidth: "870px", minWidth: "640px" },
      { aspectRatio: "40 / 30", maxWidth: "40px", minWidth: "40px" },
    ];
    expect([shape(PITS), shape(LEAF)]).toEqual(shapes);
    expect([caption(cardOf(dialog, PITS)), caption(cardOf(dialog, LEAF))]).toEqual([PITS.caption, LEAF.caption]);
    expect(dialog.querySelector("figure img")).toBeNull();
    expect(within(dialog).queryByText(FAILED)).toBeNull();

    const box = boxOf(dialog, PITS);
    await arrives(PITS);
    expect(boxOf(dialog, PITS)).toBe(box);
    expect(box.querySelector("img")).toHaveAttribute("alt", PITS.caption);
    expect([shape(PITS), shape(LEAF)]).toEqual(shapes);
    // The other is still on its way.
    expect(cardOf(dialog, LEAF).querySelector("img")).toBeNull();
  });

  it("say so when they could not be loaded, or the browser cannot draw them, and keep their captions", async () => {
    const dialog = await openDetails([PITS, LEAF]);
    await reply(PITS, { ok: false, status: 404 });
    await arrives(LEAF);
    expect(within(cardOf(dialog, PITS)).getByText(FAILED)).toBeInTheDocument();
    expect(within(cardOf(dialog, LEAF)).queryByText(FAILED)).toBeNull();
    fireEvent.error(within(cardOf(dialog, LEAF)).getByRole("img", { name: LEAF.caption }));
    for (const picture of [PITS, LEAF]) {
      const card = cardOf(dialog, picture);
      expect(within(card).getByText(FAILED)).toBeInTheDocument();
      expect(card.querySelector("img")).toBeNull();
      expect(caption(card)).toBe(picture.caption);
    }
  });
});
