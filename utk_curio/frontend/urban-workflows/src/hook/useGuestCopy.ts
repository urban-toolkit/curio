import { useState } from "react";
import { useLocation } from "react-router-dom";

import { useOptionalToastContext } from "../providers/ToastProvider";
import { useUserContext } from "../providers/userContext";
import { getToken } from "../utils/authApi";
import { bringingGuestCopy, guestCopyOf, keepGuestCopy } from "../utils/guestCopy";

/**
 * What a hosted guest brings along to the account they create, or sign in to,
 * on this page (`utils/guestCopy.ts`): nothing for anyone the message on one of
 * Curio's dataflows did not lead here.
 */
export function useGuestCopy() {
  const { state } = useLocation();
  const { user } = useUserContext();
  // As the page opened. The person is no guest any more once they are in the
  // account, before their copy is there to go to.
  const [copy] = useState(() => (user?.is_guest ? guestCopyOf(state) : null));
  const toast = useOptionalToastContext();

  /** Asked before the person enters the account, whose sign-in replaces the
   *  guest's in the browser: what says, once they are in, the page to open,
   *  the copy's, or *elsewhere* with nothing to bring. */
  const opensAfter = (elsewhere: string): (() => Promise<string>) => {
    const guestToken = getToken();
    return async () =>
      copy && guestToken
        ? keepGuestCopy(copy, guestToken, (message, variant) => toast?.showToast(message, variant))
        : elsewhere;
  };

  return {
    copy,
    /** The state that hands it to the other page. */
    state: copy ? bringingGuestCopy(copy) : undefined,
    opensAfter,
  };
}
