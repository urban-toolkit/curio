/**
 * What a new node starts with on someone else's dataflow.
 *
 * An editor the owner invited drags the nodes of the packages the owner's
 * dataflow uses, which the editor's account may lack, so the canvas asks for
 * the starters of that dataflow. It asks as soon as the room names the person
 * an editor, on a canvas that was open before the invitation too.
 */
import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom";

const mockRoom: { role: "owner" | "editor" | "watcher" | null } = { role: null };
jest.mock("../../providers/CollaborationProvider", () => ({
  useCollab: () => ({ ...mockRoom }),
}));

import StarterProvider, { useStarterContext } from "../../providers/StarterProvider";
import { clearCurrentProject, setCurrentProject } from "../../registry/projectPackagesStore";

const DATAFLOW = "anas-dataflow";
const DEPTH = "ai.test.flood-tools/depth@1";
const HERS = {
  id: "s1", type: DEPTH, name: "depth", description: "", accessLevel: "ANY", code: "return depth(2)", custom: false,
};

/** The dataflow each request for the starters named, or null: those of the account alone. */
let asked: (string | null)[] = [];
const originalFetch = global.fetch;

/** The code a new node of the owner's package would start with. */
function Code() {
  const { getStarters } = useStarterContext();
  return <output>{getStarters(DEPTH, false)[0]?.code ?? "no code"}</output>;
}

const canvas = () => (
  <StarterProvider>
    <Code />
  </StarterProvider>
);

beforeEach(() => {
  asked = [];
  mockRoom.role = "watcher";
  global.fetch = jest.fn(async (url: string) => {
    const named = new URL(String(url), "http://curio.test").searchParams.get("dataflowId");
    asked.push(named);
    return { ok: true, status: 200, json: async () => (named === DATAFLOW ? [HERS] : []) };
  }) as unknown as typeof fetch;
  setCurrentProject(DATAFLOW, []);
});

afterEach(() => {
  global.fetch = originalFetch;
  act(() => clearCurrentProject());
});

test("someone invited while the canvas is open gets the code the owner's nodes start with", async () => {
  const { rerender } = render(canvas());
  await waitFor(() => expect(asked).toEqual([null]));
  expect(screen.getByRole("status")).toHaveTextContent("no code");

  // The owner invites them: the room names this tab an editor's.
  mockRoom.role = "editor";
  rerender(canvas());
  await waitFor(() => expect(asked).toEqual([null, DATAFLOW]));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("return depth(2)"));
});
