/**
 * A Curio without accounts signs its own page in with no password, and answers
 * 403 to a page at an address it was not started for, in words that say what to
 * do (`users/own_page.py`). Where the app would be, that page shows the words.
 * The monitor, which needs no sign-in, opens there as anywhere.
 *
 * Drives the real `apiFetch`; only `fetch` is scripted.
 */
import React from "react";
import { render, screen } from "@testing-library/react";
import Cookies from "js-cookie";

jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: jest.fn(() => Promise.resolve()),
}));

import { RequireAuth } from "../../components/RequireAuth";
import UserProvider from "../../providers/UserProvider";

const COOKIE = "session_token";
const GUEST = { id: 1, username: "guest_shared", name: "Guest", email: null, profile_image: null, type: null, is_guest: true };
const WORDS = "Curio was not started for a page at http://192.168.1.5:8080.";

const answer = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 300, status, json: () => Promise.resolve(body) });

/** The server's answer to the sign-in with no password. */
let mockSignIn: () => Promise<unknown>;
const mockFetch = jest.fn((url: string) => {
  if (String(url).endsWith("/api/config/public")) return answer(200, { curio_no_auth: true });
  if (String(url).endsWith("/api/auth/signin/auto-guest")) return mockSignIn();
  return Promise.reject(new TypeError(`unrouted ${url}`));
});

const mount = () =>
  render(
    <UserProvider>
      <p>the monitor</p>
      <RequireAuth>
        <p>the app</p>
      </RequireAuth>
    </UserProvider>,
  );

beforeEach(() => {
  (global as any).fetch = mockFetch;
  Cookies.remove(COOKIE);
});

afterEach(() => Cookies.remove(COOKIE));

test("a page the server does not sign in shows its words where the app would be", async () => {
  mockSignIn = () => answer(403, { error: WORDS });
  mount();

  const refusal = await screen.findByRole("alert");
  expect(refusal).toHaveTextContent("Curio did not sign you in");
  expect(refusal).toHaveTextContent(WORDS);
  expect(screen.queryByText("the app")).toBeNull();
  expect(screen.getByText("the monitor")).toBeInTheDocument();
  expect(Cookies.get(COOKIE)).toBeUndefined();
});

test("a page the server signs in shows the app and no refusal", async () => {
  mockSignIn = () => answer(200, { user: GUEST, token: "new-token" });
  mount();

  expect(await screen.findByText("the app")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(Cookies.get(COOKIE)).toBe("new-token");
});
