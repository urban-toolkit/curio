import type { BrowserStep } from "../JavaScriptInterpreter";
import { getCurrentProjectId } from "../registry/projectPackagesStore";
import { getToken } from "./authApi";
import { backendUrl } from "./backendUrl";
import { LISTS_INPUTS, storedInputRef } from "./flowOutputRef";
import { requestHeaders } from "./requestHeaders";

// One node run on the backend, as both interpreters send it.
//
// The browser keeps no clock of its own on a run. The backend answers every
// run, and its own timeout is the node's (#863). A clock here would also count
// the run's wait for a turn or a free slot in the sandbox, and give up on a
// node the backend still runs (#888). Runs on the server (useServerRun) leave
// the timeout to the backend the same way.

// The nodes whose run the backend still holds, with how many runs each.
const openRuns = new Map<string, number>();

/** Whether the backend still holds a run of the node: it is waiting for its
 *  turn or running, and will be answered, so it is not stuck. */
export function nodeRunIsOpen(nodeId: string): boolean {
    return (openRuns.get(nodeId) ?? 0) > 0;
}

function countOpenRun(nodeId: string, change: 1 | -1): void {
    const count = (openRuns.get(nodeId) ?? 0) + change;
    if (count > 0) openRuns.set(nodeId, count);
    else openRuns.delete(nodeId);
}

// The nodes of the run going on that may reuse what the dataflow's runs kept:
// each one, but those the run was asked to compute again (useRunAll). Their
// requests say `reuseKept`, so the backend answers a node whose key holds a
// kept output with it and runs nothing, as a dashboard visitor's step is
// answered.
const reusable = new Set<string>();

/** Let the nodes *nodeIds*, which the run going on starts now, reuse what was kept. */
export function markReusable(nodeIds: Iterable<string>): void {
    for (const nodeId of nodeIds) reusable.add(nodeId);
}

// Those of them for which no server takes new runs, in a run that the page
// started by itself after an agent's change (useAutoRun). Their requests say
// `send: false`, which takes away what a person's play may do and gives nothing.
const sendless = new Set<string>();

/** Have no server take new runs for the nodes *nodeIds*, which the run going on starts now. */
export function markSendless(nodeIds: Iterable<string>): void {
    for (const nodeId of nodeIds) sendless.add(nodeId);
}

/** The node's part in the run is over, or with no node the run is: its next requests run, as a person's. */
export function unmarkReusable(nodeId?: string): void {
    for (const marks of [reusable, sendless]) {
        if (nodeId === undefined) marks.clear();
        else marks.delete(nodeId);
    }
}

/** A run of this tab as it was asked for, and the output it gave. What a
 *  browser made goes by the step it ran, without its rows, and what an Autark
 *  loader loaded by its document, without the code the page compiled it to. */
export interface RanHere {
    output: string;
    language: "python" | "javascript";
    code: string;
    nodeType: string;
    nodeId: string;
    input: unknown;
    inputSlots?: number[];
    resultOf?: BrowserStep;
    loads?: string;
}

/** The most runs of this tab kept, and so told: the most the server reads
 *  (`MAX_RAN_HERE` in backend execution/node_exec.py). */
export const MAX_RAN_HERE = 200;
/** The longest code of a run that is kept: longer, it is rows a browser hands
 *  on, which tell nothing of what they were made of. */
const MAX_RAN_CODE = 100_000;

// The runs this tab made on the open dataflow, by the output each gave, the
// one used last at the end. A node of a package only the dataflow's owner has
// tells the server of those its input came from (`ranHere`), which says by them
// whether anything above the node changed (backend link_package_nodes.py).
const ranHere = new Map<string, RanHere>();
let ranHereOn: string | undefined;

/** The runs kept of the open dataflow: another one in the tab starts them anew. */
function runsOfTheOpenDataflow(): Map<string, RanHere> {
    const open = getCurrentProjectId();
    if (open !== ranHereOn) ranHere.clear();
    ranHereOn = open;
    return ranHere;
}

/** The outputs *input* names, one to a circle, as the server reads them
 *  (`parse_input_ref`). */
function outputsNamed(input: unknown): string[] {
    const { dataType, data, filename, path } = (input ?? {}) as Record<string, unknown>;
    if (LISTS_INPUTS.has(dataType) && Array.isArray(data)) return data.flatMap((each) => outputsNamed(each));
    const name = [filename, path].find((each) => typeof each === "string" && each.trim() !== "");
    return typeof name === "string" ? [name] : [];
}

/** The runs of this tab that what *input* names came from, however far up, the nearest first. */
export function runsAbove(input: unknown): RanHere[] {
    const kept = runsOfTheOpenDataflow();
    const above = new Map<string, RanHere>();
    const names = outputsNamed(input);
    // The list grows as it is walked, up to what no run of this tab gave.
    for (const name of names) {
        const run = kept.get(name);
        if (!run || above.has(name)) continue;
        above.set(name, run);
        names.push(...outputsNamed((run.resultOf ?? run).input));
    }
    return [...above.values()];
}

/** Keep the run *body* asked for, which gave *output*. The runs it came from
 *  stay as long as it does, and past `MAX_RAN_HERE` the oldest go. */
export function keepRun(
    language: RanHere["language"], body: Record<string, unknown>, nodeId: string, output: unknown,
): void {
    const { code = "", nodeType, inputSlots, resultOf, loads } = body as Partial<RanHere>;
    const input = storedInputRef(body.input);
    if (typeof output !== "string" || !output || !nodeType || input === null) return;
    const toldByItsCode = !resultOf && !loads;
    if (toldByItsCode && code.length > MAX_RAN_CODE) return;
    const run: RanHere = {
        output, language, code: toldByItsCode ? code : "", nodeType, nodeId, input: input || body.input,
        ...(inputSlots ? { inputSlots } : {}),
        ...(resultOf ? { resultOf: { ...resultOf, storedAs: undefined } } : {}),
        ...(loads ? { loads } : {}),
    };
    const kept = runsOfTheOpenDataflow();
    for (const each of [...runsAbove((resultOf ?? run).input).reverse(), run]) {
        kept.delete(each.output);
        kept.set(each.output, each);
    }
    for (const oldest of kept.keys()) {
        if (kept.size <= MAX_RAN_HERE) break;
        kept.delete(oldest);
    }
}

async function readReply(response: Response): Promise<any> {
    let json: any = null;
    try {
        json = await response.json();
    } catch (error: any) {
        throw new Error(
            `Backend returned invalid JSON (${response.status}): ${error?.message || String(error)}`
        );
    }

    if (!response.ok) {
        // Backend now returns clean JSON for sandbox timeouts /
        // connection errors (see _sandbox_call in routes.py).
        if (json?.error === "sandbox_timeout" || json?.error === "sandbox_unreachable") {
            throw new Error(json.message || `Backend execution failed with status ${response.status}`);
        }
        throw new Error(
            json?.stderr || `Backend execution failed with status ${response.status}`
        );
    }

    return json;
}

function describeFailure(error: any, url: string, sentAt: number): string {
    const baseMsg: string = error?.message || String(error);
    if (!/Failed to fetch|NetworkError/i.test(baseMsg)) return baseMsg;
    const elapsedMs = Math.round(performance.now() - sentAt);
    const causeMsg: string | undefined =
        error?.cause && (error.cause.message || String(error.cause));
    let summary =
        `Transport error: ${baseMsg}\n` +
        `URL: ${url}\n` +
        `Elapsed: ${(elapsedMs / 1000).toFixed(1)}s\n` +
        `The backend dropped the connection mid-flight. ` +
        `Likely causes: backend crashed, sandbox unreachable, or the response exceeded a server-side limit. ` +
        `Check the backend log.`;
    if (causeMsg) summary += `\nCause: ${causeMsg}`;
    return summary;
}

/** How long a run waits before it first asks how far its node's downloads
 *  have come, and then between two asks: a run answered sooner asks nothing. */
export const PROGRESS_ASK_MS = 1000;

/** The id a run is posted with, which its asks of its progress name. */
function newProgressId(): string {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/**
 * Ask the backend, every PROGRESS_ASK_MS while a run waits, how far the
 * downloads on first use of what its node reads have come
 * (`GET <path>/progress?play=<progressId>`), and hand each new message to
 * *show*: an empty one once they are over. Returns what stops the asking.
 */
function askProgress(path: string, progressId: string, show: (message: string) => void): () => void {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let shown = "";
    const ask = async () => {
        timer = null;
        try {
            const response = await fetch(
                `${backendUrl()}${path}/progress?play=${encodeURIComponent(progressId)}`,
                { headers: requestHeaders(getToken()) },
            );
            // A backend with no such ask is asked no more; one that could not
            // answer this time (a 502 or 503 while it is busy) is asked again.
            if (response.status === 404) stopped = true;
            const answer = response.ok && !stopped ? await response.json() : null;
            const message = typeof answer?.message === "string" ? answer.message : null;
            if (!stopped && message !== null && message !== shown) {
                shown = message;
                show(message);
            }
        } catch {
            // An ask that did not get through: the next one tries again.
        }
        if (!stopped) timer = setTimeout(ask, PROGRESS_ASK_MS);
    };
    timer = setTimeout(ask, PROGRESS_ASK_MS);
    return () => {
        stopped = true;
        if (timer !== null) clearTimeout(timer);
    };
}

/** POST one node run to *path* and hand its reply to *onReply*, or a sentence
 *  saying why it failed to *onFailure*. With *onProgress*, while the run
 *  waits, each new word of how far its node's downloads on first use have
 *  come is handed to it (an empty one once they are over), until the run is
 *  answered. */
export function runNodeOnBackend(
    path: "/processPythonCode" | "/processJavaScriptCode",
    body: Record<string, unknown>,
    nodeId: string,
    onReply: (json: any) => void,
    onFailure: (message: string) => void,
    onProgress?: (message: string) => void,
): void {
    const url = backendUrl() + path;
    const sentAt = performance.now();
    const progressId = onProgress ? newProgressId() : null;
    let answered = false;
    const stopAsking = progressId && onProgress
        ? askProgress(path, progressId, (message) => { if (!answered) onProgress(message); })
        : () => undefined;
    const settle = () => {
        answered = true;
        stopAsking();
    };
    countOpenRun(nodeId, 1);
    const sent = {
        ...body, ...(reusable.has(nodeId) ? { reuseKept: true } : {}), ...(sendless.has(nodeId) ? { send: false } : {}),
    };
    fetch(url, {
        method: "POST",
        body: JSON.stringify(progressId ? { ...sent, progressId } : sent),
        headers: requestHeaders(getToken(), { "Content-type": "application/json; charset=UTF-8" }),
    })
        .then(readReply)
        .then((json) => {
            settle();
            keepRun(path === "/processPythonCode" ? "python" : "javascript", body, nodeId, json?.output?.path);
            onReply(json);
        })
        .catch((error: any) => {
            settle();
            onFailure(describeFailure(error, url, sentAt));
        })
        .finally(() => countOpenRun(nodeId, -1));
}
