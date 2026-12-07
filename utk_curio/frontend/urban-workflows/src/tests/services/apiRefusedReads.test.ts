/**
 * A read the server refused in its user's words fails `fetchData` and
 * `fetchPreviewData` in those words: `/get` and `/get-preview` answer
 * "Error loading artifact: " or "Error loading preview: " and why, as "This
 * output holds more than 256 MiB of JSON, more than Curio reads.", and each
 * view that shows a failed read shows them. Any other failed read keeps its
 * message, so an answer that is a status line, as "Error loading artifact:
 * 404 Client Error", or a transport's JSON never reaches the canvas as words.
 */
import { fetchData, fetchPreviewData } from "../../services/api";

jest.mock("../../utils/authApi", () => ({ getToken: () => "test-token" }));
jest.mock("../../utils/backendUrl", () => ({ backendUrl: () => "http://backend" }));

const TOO_MUCH = "This output holds more than 256 MiB of JSON, more than Curio reads.";

/** A failed answer: its status, its status text and the text of its body. */
function failed(status: number, statusText: string, text: string) {
    return { ok: false, status, statusText, headers: new Headers(), text: async () => text };
}

/** The Arrow try's answer for a dict or a list, which only JSON serves. */
function unsupportedMediaType() {
    return failed(415, "UNSUPPORTED MEDIA TYPE", JSON.stringify({ error: "not_acceptable" }));
}

/** A read of the artifact `a1`: its words' prefix, the message a failed read
 * keeps, and the requests it makes, each answered in turn. */
interface Read {
    name: string;
    read: (fileName: string) => Promise<unknown>;
    prefix: string;
    kept: (statusText: string) => string;
    answering: (answer: ReturnType<typeof failed>) => jest.Mock;
}

const READS: Read[] = [
    {
        name: "fetchData",
        read: fetchData,
        prefix: "Error loading artifact: ",
        kept: (statusText) => `Failed to fetch file http://backend/get?fileName=a1: ${statusText}`,
        // The Arrow try first, which a dict or a list is answered 415, then JSON.
        answering: (answer) => jest.fn().mockResolvedValueOnce(unsupportedMediaType()).mockResolvedValueOnce(answer),
    },
    {
        name: "fetchPreviewData",
        read: fetchPreviewData,
        prefix: "Error loading preview: ",
        kept: (statusText) => `Failed to fetch preview http://backend/get-preview?fileName=a1: ${statusText}`,
        answering: (answer) => jest.fn().mockResolvedValueOnce(answer),
    },
];

const originalFetch = global.fetch;
let quiet: jest.SpyInstance[] = [];

beforeEach(() => {
    quiet = [
        jest.spyOn(console, "log").mockImplementation(() => {}),
        jest.spyOn(console, "warn").mockImplementation(() => {}),
        jest.spyOn(console, "error").mockImplementation(() => {}),
    ];
});

afterEach(() => {
    global.fetch = originalFetch;
    quiet.forEach((spy) => spy.mockRestore());
});

for (const { name, read, prefix, kept, answering } of READS) {
    describe(name, () => {
        test("a read refused in words fails in exactly those words", async () => {
            global.fetch = answering(failed(500, "INTERNAL SERVER ERROR", prefix + TOO_MUCH)) as unknown as typeof fetch;

            await expect(read("a1")).rejects.toThrow(new Error(prefix + TOO_MUCH));
        });

        test("an answer that is a status line naming an address keeps today's message", async () => {
            const statusLine = `${prefix}500 Server Error: INTERNAL SERVER ERROR for url: http://127.0.0.1:5003/get?fileName=a1`;
            global.fetch = answering(failed(500, "INTERNAL SERVER ERROR", statusLine)) as unknown as typeof fetch;

            await expect(read("a1")).rejects.toThrow(new Error(kept("INTERNAL SERVER ERROR")));
        });

        test("an answer that is a status in words keeps today's message", async () => {
            global.fetch = answering(failed(500, "INTERNAL SERVER ERROR", `${prefix}404 Client Error`)) as unknown as typeof fetch;

            await expect(read("a1")).rejects.toThrow(new Error(kept("INTERNAL SERVER ERROR")));
        });

        test("a transport's JSON keeps today's message", async () => {
            const transport = JSON.stringify({
                error: "sandbox_unreachable",
                message: "Could not reach the sandbox on /get. Check that the sandbox process is running.",
                path: "/get",
            });
            global.fetch = answering(failed(502, "BAD GATEWAY", transport)) as unknown as typeof fetch;

            await expect(read("a1")).rejects.toThrow(new Error(kept("BAD GATEWAY")));
        });
    });
}
