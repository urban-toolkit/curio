/**
 * A Curio without accounts signs its own page in with no password, and answers
 * 403 to a page at an address it was not started for, in words that say what to
 * do (`users/own_page.py`). Where the app would be, a page that is not signed
 * in shows why: those words, or what went wrong, which the monitor's error log
 * gets too. The monitor, which needs no sign-in, opens there as anywhere.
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
/** What the page told the monitor's error log. */
let mockReports: string[];
const mockFetch = jest.fn((url: string, opts?: RequestInit) => {
  if (String(url).endsWith("/api/config/public")) return answer(200, { curio_no_auth: true });
  if (String(url).endsWith("/api/auth/signin/auto-guest")) return mockSignIn();
  if (String(url).endsWith("/api/monitor/errors/client")) {
    mockReports.push(JSON.parse(String(opts?.body)).message);
    return answer(204, undefined);
  }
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
  mockReports = [];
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
  // A refusal is no fault, so the monitor's error log hears nothing of it.
  expect(mockReports).toEqual([]);
});

const DISK_ERROR = "Curio could not finish this now: disk I/O error.";

test.each([
  ["a server error", () => answer(503, { error: DISK_ERROR }), DISK_ERROR],
  ["no answer", () => Promise.reject(new TypeError("Failed to fetch")), "Failed to fetch"],
])("a sign-in that ends in %s says so where the app would be", async (_, reply, words) => {
  mockSignIn = reply;
  mount();

  const refusal = await screen.findByRole("alert");
  expect(refusal).toHaveTextContent("Curio did not sign you in");
  expect(refusal).toHaveTextContent(words);
  expect(screen.queryByText("the app")).toBeNull();
  expect(screen.getByText("the monitor")).toBeInTheDocument();
  expect(mockReports).toEqual([`Curio did not sign this page in: ${words}`]);
});

test("a page the server signs in shows the app and no refusal", async () => {
  mockSignIn = () => answer(200, { user: GUEST, token: "new-token" });
  mount();

  expect(await screen.findByText("the app")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(Cookies.get(COOKIE)).toBe("new-token");
  expect(mockReports).toEqual([]);
});
