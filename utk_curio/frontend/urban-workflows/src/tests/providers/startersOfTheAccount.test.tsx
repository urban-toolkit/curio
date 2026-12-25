/**
 * The starters a page holds are its own account's alone, in the tab of an
 * editor of someone else's dataflow too. The owner can save her packages again
 * at any time, and this page writes the starters it holds into any new node
 * with no code, so hers are read at each drop of a node of them, for that node
 * alone (dropsOfTheOwnersPackage).
 */
import React from "react";
import { act, render } from "@testing-library/react";

const mockRoom = { role: "editor" };
jest.mock("../../providers/CollaborationProvider", () => ({ useCollab: () => mockRoom }));

import StarterProvider from "../../providers/StarterProvider";
import { clearCurrentProject, markOpenedFromLink, setCurrentProject } from "../../registry/projectPackagesStore";

const DATAFLOW = "anas-dataflow";
const originalFetch = global.fetch;

afterEach(() => {
  global.fetch = originalFetch;
  clearCurrentProject();
});

test("an editor's tab asks for the starters of its own account alone", async () => {
  // The dataflow each request for the starters names.
  const asked: (string | null)[] = [];
  global.fetch = jest.fn(async (url: string) => {
    asked.push(new URL(String(url), "http://curio.test").searchParams.get("dataflowId"));
    return { ok: true, status: 200, json: async () => [] };
  }) as unknown as typeof fetch;
  setCurrentProject(DATAFLOW, []);
  markOpenedFromLink(DATAFLOW);

  render(<StarterProvider>{null}</StarterProvider>);
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(asked).toEqual([null]);
});
