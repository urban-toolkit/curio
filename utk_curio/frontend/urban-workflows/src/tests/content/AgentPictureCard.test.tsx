/**
 * A picture a turn saw of a chart or a map (view.picture) shows on a card of
 * its own, in the boards' words: in the asker's chat the picture as their
 * tab drew it, read for them alone, with its size; in every other member's
 * chat what it showed, with no picture and no read; and once the picture is
 * no longer kept, the dashed box that says so and when pictures go. A
 * picture of an image a node made (node.output.picture) shows on the same
 * card, titled with its row and a video's time, drawn by the server.
 */
import fs from "fs";
import path from "path";
import React from "react";
import { render, screen, waitFor } from "@testing-library/react";

import {
  AgentPictureCard,
  PICTURE_GONE,
  PICTURES_GO,
  askersCaption,
  othersCaption,
  pictureAlt,
  pictureTitle,
} from "../../components/agents/content/AgentPictureCard";
import type { AgentPicturePart } from "../../services/agents";

const PNG = new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });

const part = (overrides: Partial<AgentPicturePart> = {}): AgentPicturePart => ({
  type: "picture",
  pictureId: "pic-1",
  nodeId: "chart",
  title: "Building heights",
  width: 760,
  height: 520,
  askedBy: { account: "9", name: "Ana" },
  ...overrides,
});

const realCreate = URL.createObjectURL;
const realRevoke = URL.revokeObjectURL;
beforeEach(() => {
  URL.createObjectURL = jest.fn(() => "blob:picture-1");
  URL.revokeObjectURL = jest.fn();
});
afterEach(() => {
  URL.createObjectURL = realCreate;
  URL.revokeObjectURL = realRevoke;
});

describe("the picture's card", () => {
  test("the boards' words", () => {
    expect(askersCaption({ width: 760, height: 520 })).toBe(
      "As your tab showed it, 760 × 520. Only you see this picture.",
    );
    expect(othersCaption("Ana")).toBe("The picture showed Ana's view, so only Ana sees it.");
    expect(PICTURE_GONE).toBe("Picture no longer kept");
    expect(PICTURES_GO).toBe(
      "Pictures go after 30 days, when this chat is cleared, or when this agent or the dataflow is removed.",
    );
  });

  test("in the asker's chat, the picture as their tab drew it, read for them, with its size", async () => {
    const readPicture = jest.fn(async () => PNG);
    const { unmount } = render(<AgentPictureCard part={part()} viewerAccount="9" readPicture={readPicture} />);
    expect(screen.getByText("Looked at Building heights")).toBeInTheDocument();
    const picture = await screen.findByRole("img", { name: "Picture of Building heights as your tab showed it" });
    expect(picture).toHaveAttribute("src", "blob:picture-1");
    expect(readPicture).toHaveBeenCalledWith("pic-1");
    expect(URL.createObjectURL).toHaveBeenCalledWith(PNG);
    expect(screen.getByText("As your tab showed it, 760 × 520. Only you see this picture.")).toBeInTheDocument();
    // Its bytes are let go with the card.
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:picture-1");
  });

  test("the card names the node as its header does now, else as it was named when the picture was drawn", () => {
    const { rerender } = render(<AgentPictureCard part={part()} viewerAccount="7" nodeName="Tallest towers" />);
    expect(screen.getByText("Looked at Tallest towers")).toBeInTheDocument();
    rerender(<AgentPictureCard part={part({ title: "" })} viewerAccount="7" />);
    expect(screen.getByText("Looked at chart")).toBeInTheDocument();
  });

  test("in another member's chat, what the picture showed, with no picture and no read", async () => {
    const readPicture = jest.fn(async () => PNG);
    render(<AgentPictureCard part={part()} viewerAccount="7" readPicture={readPicture} />);
    expect(screen.getByText("Looked at Building heights")).toBeInTheDocument();
    expect(screen.getByText("The picture showed Ana's view, so only Ana sees it.")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(readPicture).not.toHaveBeenCalled();
    expect(screen.queryByText(/Only you see this picture/)).toBeNull();
  });

  test("once the picture is no longer kept, a dashed box says so and when pictures go", async () => {
    const gone = Object.assign(new Error("no such picture is kept"), { status: 404 });
    render(<AgentPictureCard part={part()} viewerAccount="9" readPicture={jest.fn(async () => Promise.reject(gone))} />);
    expect(await screen.findByText("Picture no longer kept")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Pictures go after 30 days, when this chat is cleared, or when this agent or the dataflow is removed.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByText(/Only you see this picture/)).toBeNull();
  });

  test("a picture the server says is someone else's reads as another member's card", async () => {
    const theirs = Object.assign(new Error("only whoever asked for a picture sees it"), { status: 403 });
    render(<AgentPictureCard part={part()} viewerAccount="9" readPicture={jest.fn(async () => Promise.reject(theirs))} />);
    expect(await screen.findByText("The picture showed Ana's view, so only Ana sees it.")).toBeInTheDocument();
  });

  test("while the picture is read its box waits empty; a read that fails otherwise keeps the caption alone", async () => {
    let fail: (error: Error) => void = () => undefined;
    const readPicture = jest.fn(() => new Promise<Blob>((_resolve, reject) => { fail = reject; }));
    const { container } = render(<AgentPictureCard part={part()} viewerAccount="9" readPicture={readPicture} />);
    // The box the picture will fill (the CSS module's class names are their own keys here).
    expect(container.querySelector(".thumb")).not.toBeNull();
    fail(new Error("offline"));
    await waitFor(() => expect(container.querySelector(".thumb")).toBeNull());
    expect(screen.getByText("As your tab showed it, 760 × 520. Only you see this picture.")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByText("Picture no longer kept")).toBeNull();
  });

  test("an image a node made is titled with its row and a video's time, and its caption says the server drew it", async () => {
    const photo = part({ pictureId: "pic-2", nodeId: "photos", title: "Street photos", tool: "node.output.picture",
      row: 3, width: 1600, height: 1200 });
    const frame = { ...photo, pictureId: "pic-3", at: 12.5 };
    expect(pictureTitle("Street photos", photo)).toBe("Looked at Street photos, row 3");
    expect(pictureTitle("Street photos", frame)).toBe("Looked at Street photos, row 3 at 12.5 s");
    expect(pictureTitle("Heat raster", part({ tool: "node.output.picture" }))).toBe("Looked at Heat raster");
    // A closer look says it shows a part of the image.
    const closer = { ...photo, area: [0, 0.25, 0.5, 0.75] };
    expect(pictureTitle("Street photos", closer)).toBe("Looked at part of Street photos, row 3");
    expect(pictureAlt("Street photos", closer)).toBe("Picture of part of Street photos, row 3 as the server drew it");
    expect(askersCaption(photo)).toBe("As the server drew it, 1600 × 1200. Only you see this picture.");
    expect(othersCaption("Ana", photo)).toBe(
      "The picture showed the node's output as Ana's canvas shows it, so only Ana sees it.",
    );

    const readPicture = jest.fn(async () => PNG);
    const { unmount } = render(<AgentPictureCard part={frame} viewerAccount="9" readPicture={readPicture} />);
    expect(screen.getByText("Looked at Street photos, row 3 at 12.5 s")).toBeInTheDocument();
    expect(
      await screen.findByRole("img", { name: "Picture of Street photos, row 3 at 12.5 s as the server drew it" }),
    ).toHaveAttribute("src", "blob:picture-1");
    expect(readPicture).toHaveBeenCalledWith("pic-3");
    expect(screen.getByText("As the server drew it, 1600 × 1200. Only you see this picture.")).toBeInTheDocument();
    expect(screen.queryByText(/your tab/)).toBeNull();
    unmount();

    // Another member reads which image it was and whose canvas it was drawn for, with no read.
    const othersRead = jest.fn(async () => PNG);
    render(<AgentPictureCard part={photo} viewerAccount="7" readPicture={othersRead} />);
    expect(screen.getByText("Looked at Street photos, row 3")).toBeInTheDocument();
    expect(
      screen.getByText("The picture showed the node's output as Ana's canvas shows it, so only Ana sees it."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(othersRead).not.toHaveBeenCalled();
  });

  test("its look is the boards': the card, the title, the picture's box and the dashed box, in the palette's tokens", () => {
    const css = fs.readFileSync(
      path.resolve(__dirname, "../../components/agents/content/AgentPictureCard.module.css"),
      "utf8",
    );
    const rule = (name: string) => new RegExp(`\\.${name}\\s*{([^}]*)}`).exec(css)?.[1] ?? "";
    expect(rule("card")).toMatch(/padding:\s*12px 16px/);
    expect(rule("card")).toMatch(/background:\s*var\(--curio-surface-muted\)/);
    expect(rule("card")).toMatch(/border:\s*1px solid var\(--curio-border\)/);
    expect(rule("card")).toMatch(/border-radius:\s*12px/);
    expect(rule("card")).toMatch(/gap:\s*8px/);
    expect(rule("title")).toMatch(/font-size:\s*13\.6px/);
    expect(rule("title")).toMatch(/font-weight:\s*600/);
    expect(rule("title")).toMatch(/color:\s*var\(--curio-text-body\)/);
    for (const box of ["thumb", "gone"]) {
      expect(rule(box)).toMatch(/width:\s*240px/);
      expect(rule(box)).toMatch(/height:\s*120px/);
      expect(rule(box)).toMatch(/border-radius:\s*8px/);
    }
    expect(rule("gone")).toMatch(/border:\s*1px dashed var\(--curio-border-strong\)/);
    expect(rule("gone")).toMatch(/background:\s*var\(--curio-surface-faint\)/);
    expect(rule("caption")).toMatch(/font-size:\s*12px/);
    expect(rule("caption")).toMatch(/color:\s*var\(--curio-text-secondary\)/);
  });
});
