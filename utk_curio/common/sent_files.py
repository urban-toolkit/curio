"""A response that sends a file written for it alone, in a folder of its own:
the file a read made, which the sandbox streams (``sandbox/app/api.py``'s
``_streamed``), and the backend's zip downloads of a dataset's parts, of a
package and of a draft built for download."""

from __future__ import annotations


def folder_removed_once_open(response, remove):
    """*response*, which holds open the file it sends, with the folder that
    file was written in removed now by *remove*. The open file is sent whole
    all the same, so a response that ends early, whose close a server may
    never call, leaves no folder behind.

    Where an open file cannot be removed, the folder goes when the response
    ends: *remove* is called again then, so it must remove what is left each
    time it is called. A body the response passes through to the server as it
    is, as ``send_file``'s is, has its response's close skipped, so the body
    is no longer passed through: it is sent as the same bytes."""
    remove()
    response.direct_passthrough = False
    response.call_on_close(remove)
    return response
