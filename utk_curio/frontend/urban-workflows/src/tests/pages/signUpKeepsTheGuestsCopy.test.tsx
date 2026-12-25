/**
 * A guest's work comes along into the account they make from the message on one
 * of Curio's dataflows, or sign in to from there.
 *
 * The sign-up page, and the sign-in page it links to, say what comes along.
 * Once there is an account, the page asks the server for the guest's copy under
 * the account's sign-in, handing over the guest's, which alone can; it then
 * opens the copy and signs the guest out. Refused, the person is signed in all
 * the same, on Curio's dataflow, and told why. A guest who comes any other way
 * is sent to the gallery, as before.
 *
 * Drives the real pages, `UserProvider`, clients and session cookie; only
 * `fetch` is scripted.
 */
import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Cookies from "js-cookie";

jest.mock("../../registry/packageRegistryBootstrap", () => ({
  refreshPackageRegistry: jest.fn(() => Promise.resolve()),
}));

import UserProvider, { useUserContext } from "../../providers/UserProvider";
import { ToastProvider } from "../../providers/ToastProvider";
import SignUp from "../../pages/auth/SignUp";
import SignIn from "../../pages/auth/SignIn";

const COOKIE = "session_token";
const CURIOS = "a1b2c3d4-0000-5000-8000-00000000c0de";
const NAME = "Linked views: the Loop's tallest buildings";
const FROM_THE_MESSAGE = { guestCopy: { id: CURIOS, name: NAME } };
const NOTE = `Curio then copies ${NAME} to your account, with your changes and their results.`;

const person = (id: number, username: string, name: string, is_guest: boolean) =>
  ({ id, username, name, email: null, profile_image: null, type: null, is_guest });
const GUEST = person(1, "guest_shared", "Shared Guest", true);
const ANA = person(7, "ana", "Ana Costa", false);

const answer = (status: number, body: unknown = {}) => ({
  ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body),
});

/** Who each token signs in, and what the server answers of a copy asked for and of a sign-up. */
let mockWho: Record<string, unknown> = {};
let mockKept: () => unknown;
let mockSignUp: () => unknown;
/** What was asked of the server, in order: the request, the sign-in it carried and its body. */
let mockAsked: Array<{ ask: string; as: string | undefined; body: unknown }> = [];

const mockFetch = jest.fn(async (url: string, init: RequestInit = {}) => {
  const path = new URL(String(url), "http://curio.test").pathname;
  const headers = (init.headers ?? {}) as Record<string, string>;
  const as = headers.Authorization?.replace("Bearer ", "");
  const ask = `${init.method ?? "GET"} ${path}`;
  if (init.method === "POST") mockAsked.push({ ask, as, body: init.body ? JSON.parse(String(init.body)) : null });
  switch (ask) {
    case "GET /api/config/public":
      return answer(200, { curio_no_auth: false, allow_guest_login: true, shared_guest_username: "guest_shared" });
    case "GET /api/auth/me":
      return as && mockWho[as] ? answer(200, mockWho[as]) : answer(401, { error: "Authorization required." });
    case "POST /api/auth/signup":
      return mockSignUp();
    case "POST /api/auth/signin":
      return answer(200, { user: ANA, token: "ana-token" });
    case "POST /api/auth/signout":
      return answer(204);
    case `POST /api/projects/${CURIOS}/keep-guest-copy`:
      return mockKept();
    default:
      return Promise.reject(new TypeError(`unrouted ${ask}`));
  }
});

/** Where the person ended up, and who the page has signed in there. */
function Where() {
  const { user } = useUserContext();
  return (
    <p data-testid="where">{useLocation().pathname} as {user?.username ?? "no one"}</p>
  );
}

async function open(pathname: string, state: unknown = FROM_THE_MESSAGE) {
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[{ pathname, state }]}>
        <UserProvider>
          <Routes>
            <Route path="/auth/signup" element={<SignUp />} />
            <Route path="/auth/signin" element={<SignIn />} />
            <Route path="*" element={<Where />} />
          </Routes>
        </UserProvider>
      </MemoryRouter>
    </ToastProvider>,
  );
  // The session check ends, and the page draws for whoever is signed in.
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
}

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) =>
  act(async () => { fireEvent.click(screen.getByRole("button", { name })); });

/** Fill the sign-up form in and send it by its *submit*. */
async function signUp(submit = "Create an account") {
  type("Name", "Ana Costa");
  type("Username", "ana");
  type("Password", "a long password");
  type("Confirm Password", "a long password");
  await press(submit);
}
async function signIn() {
  type("Username or Email", "ana");
  type("Password", "a long password");
  await press("Sign in");
}

const endsAt = (where: string) =>
  waitFor(() => expect(screen.getByTestId("where").textContent).toBe(where));
const asked = () => mockAsked.map(({ ask, as }) => [ask, as]);
const KEEP = `POST /api/projects/${CURIOS}/keep-guest-copy`;

let errorSpy: jest.SpyInstance;

beforeEach(() => {
  (global as any).fetch = mockFetch;
  Cookies.set(COOKIE, "guest-token");
  mockWho = { "guest-token": GUEST, "ana-token": ANA };
  mockAsked = [];
  mockSignUp = () => answer(201, { user: ANA, token: "ana-token" });
  mockKept = () => answer(201, { id: "ana-copy", name: `${NAME} (copy)` });
  errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  errorSpy.mockRestore();
  Cookies.remove(COOKIE);
});

describe("the page the message leads to", () => {
  test("lets the guest in, says what comes along, and offers no other guest sign-in", async () => {
    await open("/auth/signup");

    expect(screen.getByRole("heading", { name: "Create an account" })).toBeInTheDocument();
    expect(screen.getByTestId("guest-copy-note")).toHaveTextContent(NOTE);
    expect(screen.getByRole("button", { name: "Create an account" })).toBeInTheDocument();
    // A second guest sign-in is another guest's, who has no copy.
    expect(screen.queryByRole("button", { name: "Continue as Guest" })).toBeNull();
  });

  test("takes it along to the sign-in page, and back", async () => {
    await open("/auth/signup");
    await act(async () => { fireEvent.click(screen.getByRole("link", { name: "Sign in" })); });

    expect(screen.getByLabelText("Username or Email")).toBeInTheDocument();
    expect(screen.getByTestId("guest-copy-note")).toHaveTextContent(NOTE);
    expect(screen.queryByRole("button", { name: "Continue as Guest" })).toBeNull();

    await act(async () => { fireEvent.click(screen.getByRole("link", { name: "Create account" })); });
    expect(screen.getByLabelText("Confirm Password")).toBeInTheDocument();
    expect(screen.getByTestId("guest-copy-note")).toHaveTextContent(NOTE);
  });
});

describe("the guest's copy goes into the account", () => {
  test("after signing up: it opens there, and the guest is signed out", async () => {
    await open("/auth/signup");
    await signUp();
    await endsAt("/dataflow/ana-copy as ana");

    // Under the account's sign-in, with the guest's; then the guest's ends.
    expect(asked()).toEqual([
      ["POST /api/auth/signup", "guest-token"],
      [KEEP, "ana-token"],
      ["POST /api/auth/signout", "guest-token"],
    ]);
    expect(mockAsked[1].body).toEqual({ guest_token: "guest-token" });
    expect(Cookies.get(COOKIE)).toBe("ana-token");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("after signing in to an account from there", async () => {
    await open("/auth/signin");
    await signIn();
    await endsAt("/dataflow/ana-copy as ana");

    expect(asked()).toEqual([
      ["POST /api/auth/signin", "guest-token"],
      [KEEP, "ana-token"],
      ["POST /api/auth/signout", "guest-token"],
    ]);
    expect(mockAsked[1].body).toEqual({ guest_token: "guest-token" });
    expect(Cookies.get(COOKIE)).toBe("ana-token");
  });

  test("without some of its files says so, and opens all the same", async () => {
    const why = "The files of Loop buildings could not be copied: No space left on device.";
    mockKept = () => answer(201, { id: "ana-copy", name: NAME, files_not_copied: why });
    await open("/auth/signup");
    await signUp();
    await endsAt("/dataflow/ana-copy as ana");

    expect(screen.getByText(`Copied "${NAME}" to your account. ${why}`)).toBeInTheDocument();
  });

  test.each([
    ["the server refuses it", () => answer(403, { error: "That guest sign-in is over." }), "That guest sign-in is over."],
    ["the server cannot be reached", () => Promise.reject(new TypeError("Failed to fetch")), "Failed to fetch"],
  ])("when %s, the person lands signed in on Curio's dataflow, and is told why", async (_when, kept, why) => {
    mockKept = kept;
    await open("/auth/signup");
    await signUp();
    await endsAt(`/dataflow/${CURIOS} as ana`);

    expect(screen.getByRole("alert")).toHaveTextContent(`"${NAME}" was not copied to your account: ${why}`);
    expect(Cookies.get(COOKIE)).toBe("ana-token");
    // The guest's work is still the guest's: its sign-in is not ended.
    expect(asked().map(([ask]) => ask)).toEqual(["POST /api/auth/signup", KEEP]);
  });
});

test("a sign-up the server refuses asks for no copy, and leaves the guest signed in on the form", async () => {
  mockSignUp = () => answer(409, { error: "Username already taken." });
  await open("/auth/signup");
  await signUp();

  expect(screen.getByText("Username already taken.")).toBeInTheDocument();
  expect((screen.getByLabelText("Username") as HTMLInputElement).value).toBe("ana");
  expect(asked().map(([ask]) => ask)).toEqual(["POST /api/auth/signup"]);
  expect(Cookies.get(COOKIE)).toBe("guest-token");
});

describe("any other way to these pages is as before", () => {
  test.each(["/auth/signup", "/auth/signin"])("a guest who opens %s is sent to the gallery", async (page) => {
    await open(page, null);
    await endsAt("/projects as guest_shared");
  });

  test.each(["/auth/signup", "/auth/signin"])("an account that comes back to %s is sent to the gallery", async (page) => {
    Cookies.set(COOKIE, "ana-token");
    await open(page);
    await endsAt("/projects as ana");
  });

  test("someone new signs up with no note, lands in the gallery, and no copy is asked for", async () => {
    Cookies.remove(COOKIE);
    await open("/auth/signup", null);
    expect(screen.queryByTestId("guest-copy-note")).toBeNull();
    expect(screen.getByRole("button", { name: "Continue as Guest" })).toBeInTheDocument();
    await signUp("Create account");
    await endsAt("/projects as ana");

    expect(asked()).toEqual([["POST /api/auth/signup", undefined]]);
  });
});
