/**
 * Survive a failed DuckDB spatial-extension download (#318).
 *
 * autk-db's `init()` runs `INSTALL spatial; LOAD spatial;`, so every fresh
 * in-browser DuckDB fetches the extension from extensions.duckdb.org over the
 * network. Nothing in Curio asks for that and nothing can redirect it, but a
 * node pays for it: one flaky fetch failed `interaction-autk-map`'s map-only
 * node in CI with
 *
 *     Failed to execute 'send' on 'XMLHttpRequest': Failed to load
 *     'https://extensions.duckdb.org/v1.5.1/wasm_eh/spatial.duckdb_extension.wasm'
 *
 * and a map that reads its input from an upstream node has no reason to fail
 * because a CDN blinked.
 *
 * The retry rebuilds the thing rather than calling it again: the DuckDB worker
 * that failed to load the extension keeps that state, so only a fresh instance
 * can succeed. Narrow by design — anything that is not an extension-load
 * failure is rethrown on the first attempt, because retrying a Binder Error
 * just makes a broken spec slower to report.
 *
 * An extension load that ran out of memory is rethrown on the first attempt
 * too. DuckDB names the extension in that message as well ("Could not load
 * dynamic lib: spatial InternalError: out of memory", in Firefox with ten maps'
 * workers alive), but the extension was there and compiling it is what failed:
 * a fresh instance compiles it once more, in a page that has no more room.
 */

/** Default backoff. Three attempts total: the fetch is usually fine by the second. */
const DEFAULT_DELAYS_MS = [400, 1500];

const messageOf = (err: unknown): string => (typeof err === "string"
  ? err
  : ((err as any)?.message ?? String(err ?? "")));

export function isExtensionLoadError(err: unknown): boolean {
  return /extensions\.duckdb\.org|duckdb_extension/i.test(messageOf(err));
}

/** Whether *err* says the browser ran out of memory, which another attempt cannot cure. */
export function isOutOfMemory(err: unknown): boolean {
  return /out of memory/i.test(messageOf(err));
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Run *make* until it succeeds, retrying only an extension-load failure that
 * did not run out of memory.
 *
 * *make* must build whatever it needs from scratch — a new `AutkGrammar`, a new
 * `AutkDb` — because the instance that failed cannot recover.
 */
export async function withExtensionRetry<T>(
  make: () => Promise<T>,
  { delaysMs = DEFAULT_DELAYS_MS }: { delaysMs?: number[] } = {},
): Promise<T> {
  let lastErr: unknown;
  for (let attempt = 0; attempt <= delaysMs.length; attempt++) {
    try {
      return await make();
    } catch (err) {
      lastErr = err;
      if (!isExtensionLoadError(err) || isOutOfMemory(err) || attempt === delaysMs.length) throw err;
      console.warn(
        `[autk-grammar] duckdb spatial extension failed to load `
        + `(attempt ${attempt + 1}/${delaysMs.length + 1}); retrying:`,
        (err as any)?.message ?? err,
      );
      await sleep(delaysMs[attempt]);
    }
  }
  throw lastErr;
}
