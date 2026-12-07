/**
 * The words of a read the server refused in its user's words. `/get` and
 * `/get-preview` answer "Error loading artifact: " or "Error loading
 * preview: " and why, as "This output holds more than 256 MiB of JSON, more
 * than Curio reads." (`RELAYED_REFUSALS` in `backend/app/api/routes.py`).
 * Any other failed read answers its status in words, as "Error loading
 * artifact: 404 Client Error": that answer, and every other one, keeps the
 * reader's own message.
 *
 * A module of its own, not `services/api`, so every view that shows the
 * words reads them the same way, a test's stand-in for `services/api` too.
 */

/** A refusal's words: the prefix, then anything but a status. */
export const REFUSED_READ = /^Error loading (artifact|preview): (?!\d{3} )/;

/** The words of a failed answer whose body says why in its user's words,
 * or null for any other. A body that cannot be read is no such answer. */
export async function refusedReadWords(response: { text?: () => Promise<string> }): Promise<string | null> {
    if (typeof response.text !== "function") return null;
    try {
        const text = await response.text();
        return REFUSED_READ.test(text) ? text : null;
    } catch {
        return null;
    }
}

/** The message of *error* when it is a refused read's words, else null. */
export function refusalIn(error: unknown): string | null {
    const message = error instanceof Error ? error.message : null;
    return message !== null && REFUSED_READ.test(message) ? message : null;
}
