/**
 * A copy of a dataflow, Duplicate's on the Projects page and Save a copy's on
 * the canvas, and the toasts both show. Where the files of its outputs could
 * not be copied, the copy is made without them, and its answer says why
 * (`files_not_copied`): a warning toast gives those words after the copy's
 * own. A request that fails says why in an error toast. A copy that copies
 * everything shows nothing here, and its caller does what it does then.
 *
 * `showToast` is passed in, and the toast's types are imported as types
 * alone, so the tests that mock the toast provider with a factory reach this
 * code as it is.
 */
import type { ToastVariant } from "../providers/ToastProvider";

/** What a copy's answer says of the files it could not copy. */
export interface CopyAnswer {
  files_not_copied?: string | null;
}

/** The words of a copy's toasts: that it was made, and what a refusal with no words of its own says. */
export interface CopyWords {
  made: string;
  failed: string;
}

/**
 * The answer of *request*, the copy, or null when it failed, which the error
 * toast says. A copy whose outputs' files could not be copied shows the
 * warning toast.
 */
export async function copyDataflow<T extends CopyAnswer>(
  request: () => Promise<T>,
  showToast: (message: string, variant?: ToastVariant) => unknown,
  words: CopyWords,
): Promise<T | null> {
  let copy: T;
  try {
    copy = await request();
  } catch (err) {
    console.error(`${words.failed}:`, err);
    showToast((err as Error | null)?.message || words.failed, "error");
    return null;
  }
  if (copy?.files_not_copied) showToast(`${words.made}. ${copy.files_not_copied}`, "warning");
  return copy;
}
