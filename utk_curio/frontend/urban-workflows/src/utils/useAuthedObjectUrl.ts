import { useEffect, useState } from 'react';
import { backendUrl } from './backendUrl';
import { getToken } from './authApi';
import { requestHeaders } from './requestHeaders';

/** What *address* answers, when it answers well. */
async function answered(address: string, init: RequestInit): Promise<Blob> {
  const answer = await fetch(address, init);
  if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
  return answer.blob();
}

/**
 * An object URL for a same-origin `/api/...` file, fetched with the token.
 *
 * Curio's backend resolves WHICH user is asking from the bearer token, and a
 * bare `<img src>` cannot send a header, so it would resolve to the shared
 * guest and 404 for everyone signed in. Null *path* fetches nothing.
 *
 * A photo's map tile that is not on the server is answered as JSON, with the
 * address its service gives it at (`media_routes.py`). It is asked for there,
 * without the token or any header of ours, and is the file only when a
 * picture comes.
 */
export function useAuthedObjectUrl(path: string | null): { url: string | null; failed: boolean } {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setUrl(null);
    setFailed(false);
    if (!path) return;
    let revoked: string | null = null;
    let cancelled = false;
    // A page of thumbnails left before they arrive is abandoned, so its
    // requests stop holding the browser's few connections to the server
    // while the next page asks for its own.
    const controller = new AbortController();
    const { signal } = controller;
    answered(`${backendUrl()}${path}`, { headers: requestHeaders(getToken()), signal })
      .then(async (blob) => {
        if (!blob.type.startsWith('application/json')) return blob;
        const { address } = JSON.parse(await blob.text()) as { address: string };
        const tile = await answered(address, { signal });
        if (!tile.type.startsWith('image/')) throw new Error(`no picture, but ${tile.type}`);
        return tile;
      })
      .then((blob) => {
        if (cancelled) return;
        revoked = URL.createObjectURL(blob);
        setUrl(revoked);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    // Revoke on unmount and whenever the path changes, or every re-render
    // leaks a blob for the lifetime of the document.
    return () => {
      cancelled = true;
      controller.abort();
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, [path]);

  return { url, failed };
}
