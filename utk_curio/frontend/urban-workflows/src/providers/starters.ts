import { getToken } from "../utils/authApi";
import { backendUrl } from "../utils/backendUrl";
import { requestHeaders } from "../utils/requestHeaders";

/** The starters of the account's packages and, for an editor of *dataflowId*
 *  its owner invited, those of the owner's packages that dataflow uses. */
export default async function useStarters(dataflowId?: string) {
    try {
        // /starters folds in per-template starter source bodies from installed
        // packages when the request is authenticated (see
        // utk_curio/backend/app/api/routes.py → get_starters). Without the Bearer
        // token we'd only ever see the built-in presets, and a freshly-dropped
        // package node would have nothing in its starters dropdown.
        const named = dataflowId ? `?dataflowId=${encodeURIComponent(dataflowId)}` : '';
        const response = await fetch(`${backendUrl()}/starters${named}`, {
            headers: requestHeaders(getToken()),
        });
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }
        const starters = await response.json();
        return starters;
    } catch (error) {
        console.error('Failed to fetch starters:', error);
        return [];
    }
}
