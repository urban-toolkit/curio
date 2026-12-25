/**
 * What a hosted guest changed on one of Curio's dataflows comes along to the
 * account they create, or sign in to, from its canvas.
 *
 * The canvas's message leads to the sign-up page with the dataflow it is about,
 * in the history entry's state (`bringingGuestCopy`), which that page and the
 * sign-in page hand each other. Once the person is in the account, the page
 * asks the server for the guest's copy under the account's sign-in, with the
 * guest's, which says whose copy it is (`keepGuestCopy`).
 */
import type { ToastVariant } from "../providers/ToastProvider";
import { projectsApi } from "../api/projectsApi";
import { authApi } from "./authApi";
import { sayFilesNotCopied } from "./dataflowCopies";
import { SHARE_UUID_RE, dataflowPath } from "./shareLinks";

/** The dataflow of Curio's that a guest worked on, and its name on the guest's canvas. */
export interface GuestCopy {
  id: string;
  name: string;
}

/** The state of a page that *copy* comes along to. */
export function bringingGuestCopy(copy: GuestCopy): { guestCopy: GuestCopy } {
  return { guestCopy: copy };
}

/** What comes along in a page's *state*, or null. */
export function guestCopyOf(state: unknown): GuestCopy | null {
  const copy = (state as { guestCopy?: Partial<GuestCopy> } | null)?.guestCopy;
  if (typeof copy?.id !== "string" || !SHARE_UUID_RE.test(copy.id) || typeof copy.name !== "string") return null;
  return { id: copy.id, name: copy.name };
}

/**
 * Copy into the signed-in account what the guest signed in as *guestToken* has
 * of *copy*: the page to open then, the copy's. The guest's sign-in is over
 * once its work is the account's. Refused, the person is told why, and opens
 * Curio's dataflow: they are in their account all the same.
 */
export async function keepGuestCopy(
  copy: GuestCopy,
  guestToken: string,
  showToast: (message: string, variant?: ToastVariant) => unknown,
): Promise<string> {
  try {
    const kept = await projectsApi.keepGuestCopy(copy.id, guestToken);
    sayFilesNotCopied(kept, showToast, `Copied "${copy.name}" to your account`);
    // Nothing waits for it: a sign-in that is not ended ends by itself.
    void authApi.signoutOf(guestToken).catch(() => undefined);
    return dataflowPath(kept.id);
  } catch (err) {
    console.error("Could not copy the guest's dataflow:", err);
    showToast(
      `"${copy.name}" was not copied to your account: ${(err as Error | null)?.message || "the server did not say why."}`,
      "error",
    );
    return dataflowPath(copy.id);
  }
}
