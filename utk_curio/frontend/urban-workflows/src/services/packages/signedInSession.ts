import { getToken } from "../../utils/authApi";

/**
 * Remember the session signed in now. What it answers says, whenever it is
 * asked, whether that session is still the one: a request goes out as whoever
 * is signed in when it is sent, so installs asked for one after the other ask
 * this before each.
 */
export function signedInSession(): () => boolean {
  const token = getToken();
  return () => getToken() === token;
}
